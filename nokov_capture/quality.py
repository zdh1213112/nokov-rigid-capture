"""Offline capture quality checks. Uses the standard library; never loads the SDK."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass, field
import html
import json
import math
from pathlib import Path
import statistics
import sys

from .recorder import CSV_FILES, valid_pose, valid_position


CHANNELS = {
    "markers": ("markerset_name", "marker_index", "marker_name", "valid", False),
    "rigid_bodies": ("rigid_body_name", "rigid_body_id", "rigid_body_name", "valid_numeric", True),
    "rigid_markers": ("rigid_body_name", "marker_index", None, "valid", False),
    "skeleton_segments": ("skeleton_name", "segment_id", "segment_name", "valid_numeric", True),
}
TIME_FIELDS = ("device_timestamp_raw", "receive_perf_ns", "receive_unix_ns")
LIMITATIONS = [
    "valid/valid_numeric 只检查数值，不等同于 SDK 已确认跟踪有效，也不能证明绝对精度。",
    "位移和角差阈值用于定位复核事件，不是物理有效性或测量精度的判定标准。",
    "位置保留 CSV 的 mm 约定；骨骼全局/局部坐标设置未知，骨长诊断只计算原始父子位置距离。",
    "固定骨长可能来自模型约束；骨骼在缺点期间仍输出姿态，不保证该姿态准确。",
    "mean_error、params 和 sdk_latency_s 原值的语义/单位未核实，不据此推断跟踪状态或精度。",
    "未测量硬件同步或单向网络延迟；设备时间单位仅在用户显式指定时换算。",
]


def stats(values):
    """Finite-only statistics with NumPy-compatible linear percentiles."""
    ordered = sorted(v for v in values if math.isfinite(v))
    if not ordered:
        return {"count": 0, "min": None, "p50": None, "p95": None, "p99": None,
                "max": None, "mean": None, "std": None}
    def percentile(p):
        x = (len(ordered) - 1) * p
        lo = math.floor(x)
        return ordered[lo] + (ordered[math.ceil(x)] - ordered[lo]) * (x - lo)
    return {"count": len(ordered), "min": ordered[0], "p50": percentile(.5),
            "p95": percentile(.95), "p99": percentile(.99), "max": ordered[-1],
            "mean": statistics.fmean(ordered), "std": statistics.pstdev(ordered)}


def percent(n, total):
    return 100 * n / total if total else None


def rows(path):
    if not path.is_file():
        return
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        for line, row in enumerate(reader, 2):
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"{path.name}:{line}: CSV 列数不完整或存在多余列")
            yield row


def optional_json(path, warnings):
    if not path.is_file():
        warnings.append(f"缺少 {path.name}，预期对象范围可能只能由实际记录推断。")
        return {}
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} 必须为 JSON 对象")
    return value


@dataclass(slots=True)
class Sample:
    p: tuple
    q: tuple
    valid: bool
    parent: str


@dataclass
class Track:
    group: str
    key: str
    name: str
    samples: dict = field(default_factory=dict)
    duplicates: set = field(default_factory=set)
    rows: int = 0
    invalid_rows: int = 0
    flag_mismatches: int = 0
    auxiliary: Counter = field(default_factory=Counter)
    params: Counter = field(default_factory=Counter)
    errors: list = field(default_factory=list)
    norms: list = field(default_factory=list)


def expected_tracks(channel, metadata, assets, observed):
    """Expand selected/observed groups only: descriptors can include unselected assets."""
    declared = {}
    if channel == "markers":
        names = set(metadata.get("selected_hand_markersets", [])) | {g for g, _ in observed}
        for group in sorted(names):
            labels = assets.get("marker_sets", {}).get(group)
            if labels is None and metadata.get("expected_hand_markers"):
                labels = [f"marker_{i}" for i in range(int(metadata["expected_hand_markers"]))]
            for i, name in enumerate(labels or []):
                declared[group, str(i)] = name
    elif channel == "skeleton_segments":
        names = set(metadata.get("selected_skeletons", [])) | {g for g, _ in observed}
        for skeleton in assets.get("skeletons", {}).values():
            if skeleton["name"] in names:
                for key, name in skeleton.get("segments", {}).items():
                    declared[skeleton["name"], str(key)] = name
    elif channel == "rigid_bodies":
        names = set(metadata.get("selected_rigid_bodies", [])) | {g for g, _ in observed}
        for key, group in assets.get("rigid_bodies", {}).items():
            if group in names:
                declared[group, str(key)] = group
        for group in sorted(names):
            if not any(g == group for g, _ in declared.keys() | observed.keys()):
                declared[group, "unknown"] = group
    for key, name in declared.items():
        observed.setdefault(key, Track(*key, name))
    return declared


def write_csv(path, columns, data):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(data)


def default_output(source):
    return (source.parent if source.name == "nokov" else source) / "quality_analysis"


def analyze(capture_directory, output=None, *, frame_rate=None, position_step_mm=50.0,
            angle_step_deg=20.0, device_time_unit=None, mean_error_limit=1e6):
    for value in (position_step_mm, angle_step_deg, mean_error_limit):
        if not math.isfinite(value) or value <= 0:
            raise ValueError("诊断阈值必须为正的有限数值")
    if frame_rate is not None and (not math.isfinite(frame_rate) or frame_rate <= 0):
        raise ValueError("--frame-rate 必须为正的有限数值")
    if device_time_unit not in (None, "s", "ms", "us", "ns"):
        raise ValueError("未知设备时间单位")
    source = Path(capture_directory).expanduser().resolve()
    if (source / "nokov").is_dir():
        source = source / "nokov"
    output = Path(output).expanduser().resolve() if output is not None else default_output(source)
    # A new directory is required: protect raw captures and previous analysis outputs.
    if output.exists() or output == source or output in source.parents:
        raise ValueError(f"输出目录已存在或包含原始数据，请选择新目录: {output}")
    warnings = []
    metadata = optional_json(source / "capture_metadata.json", warnings)
    assets = optional_json(source / "asset_descriptions.json", warnings)
    frames = list(rows(source / "nokov_frames.csv"))
    if not frames:
        raise ValueError("nokov_frames.csv 缺失或没有数据帧")
    n = len(frames)
    numbers = [int(r["frame_no"]) for r in frames]
    perf = [int(r["receive_perf_ns"]) for r in frames]
    unix = [int(r["receive_unix_ns"]) for r in frames]
    raw = [int(r["device_timestamp_raw"]) for r in frames]
    times = [(v - perf[0]) / 1e9 for v in perf]
    dt = [(b - a) / 1e9 for a, b in zip(perf, perf[1:])]
    increments = [b - a for a, b in zip(numbers, numbers[1:])]
    raw_steps = [b - a for a, b in zip(raw, raw[1:])]
    frame_by_identity, frame_by_number = defaultdict(list), defaultdict(list)
    for i, r in enumerate(frames):
        frame_by_identity[(numbers[i], *(int(r[k]) for k in TIME_FIELDS))].append(i)
        frame_by_number[numbers[i]].append(i)
    rate = frame_rate or metadata.get("frame_rate_hz_from_description") or assets.get("frame_rate_hz")
    rate = float(rate) if rate is not None else None
    if rate is not None and (not math.isfinite(rate) or rate <= 0):
        warnings.append("描述帧率无效，未计算名义速度和缺失时长。")
        rate = None
    timing = {"receive_interval_ms": stats(v * 1000 for v in dt),
              "receive_nonincreasing_intervals": sum(v <= 0 for v in dt),
              "receive_intervals_over_1_5_nominal": sum(v > 1.5 / rate for v in dt) if rate else None,
              "device_raw_increment": stats(raw_steps),
              "device_raw_nonincreasing_intervals": sum(v <= 0 for v in raw_steps),
              "unix_minus_perf_increment_us": stats(((unix[i] - unix[i-1]) - (perf[i] - perf[i-1])) / 1000 for i in range(1, n)),
              "sdk_latency_raw": stats(float(r["sdk_latency_s"]) for r in frames if r.get("sdk_latency_s")),
              "device_time_unit": device_time_unit}
    if device_time_unit:
        factor = {"s": 1, "ms": 1e-3, "us": 1e-6, "ns": 1e-9}[device_time_unit]
        ns_per_tick = {"s": 1_000_000_000, "ms": 1_000_000, "us": 1000, "ns": 1}[device_time_unit]
        timing["device_duration_s"] = (raw[-1] - raw[0]) * factor
        timing["receive_minus_device_epoch_ms"] = stats((u - r*ns_per_tick) / 1e6 for u, r in zip(unix, raw))
    summary = {"schema": "nokov_capture_quality_v1", "source": str(source),
               "capture_status": metadata.get("status"), "simulated": metadata.get("simulated"),
               "frames": n, "frame_start": numbers[0], "frame_end": numbers[-1],
               "duration_receive_s": times[-1], "nominal_frame_rate_hz": rate,
               "receive_frame_rate_hz": (n - 1) / times[-1] if n > 1 and times[-1] > 0 else None,
               "frame_integrity": {"source_missing_frame_numbers": sum(v - 1 for v in increments if v > 1),
                                   "repeated_frame_number_rows": n - len(set(numbers)),
                                   "frame_number_resets": sum(v < 0 for v in increments)},
               "recorder_counters": {k: metadata.get(k) for k in ("queue_dropped_frames", "source_frame_gaps", "frame_number_resets", "duplicate_frames", "callback_errors")},
               "thresholds": {"position_step_mm": position_step_mm, "angle_step_deg": angle_step_deg, "mean_error_abs_limit_raw": mean_error_limit},
               "timing": timing, "channels": {}, "warnings": warnings,
               "limitations": LIMITATIONS}
    if metadata.get("status") in ("recording", "failed"):
        warnings.append("采集未正常完成，请结合 metadata 中的 error / status 检查文件完整性。")
    if any(v <= 0 for v in dt) or any(v != 1 for v in increments):
        warnings.append("存在时间或帧号异常；连续性统计跳过缺号、重置和非正接收间隔。")
    if any(metadata.get(k) for k in ("queue_dropped_frames", "callback_errors")):
        warnings.append("采集程序报告队列丢帧或回调错误，详见 recorder_counters。")
    entity_rows, group_rows, events, jumps, bones, frame_rows = [], [], [], [], [], []
    plot_series = {}
    for channel, (group_field, id_field, name_field, flag_field, pose) in CHANNELS.items():
        path = source / CSV_FILES[channel][0]
        tracks = {}
        counts = [0] * n
        channel_rows = invalid_rows = timestamp_mismatches = orphan_rows = ambiguous_rows = 0
        for r in rows(path):
            channel_rows += 1
            group, key = r[group_field], str(int(r[id_field]))
            name = r.get(name_field, key) if name_field else "Marker" + key
            track = tracks.setdefault((group, key), Track(group, key, name))
            p = tuple(float(r[k]) for k in ("x_mm", "y_mm", "z_mm"))
            q = tuple(float(r[k]) for k in ("qx", "qy", "qz", "qw")) if pose else ()
            valid = valid_pose(p + q) if pose else valid_position(p)
            track.rows += 1
            track.invalid_rows += not valid
            invalid_rows += not valid
            track.flag_mismatches += r[flag_field] != str(int(valid))
            if pose:
                if all(math.isfinite(v) for v in q):
                    track.norms.append(math.hypot(*q))
                if r.get("mean_error"):
                    error = float(r["mean_error"])
                    track.auxiliary["mean_error_nonfinite_rows"] += not math.isfinite(error)
                    track.auxiliary["mean_error_negative_rows"] += error < 0
                    track.auxiliary["mean_error_extreme_rows"] += abs(error) > mean_error_limit
                    track.errors.append(error)
                if r.get("params"):
                    track.params[str(int(r["params"]))] += 1
            number = int(r["frame_no"])
            exact = frame_by_identity.get((number, *(int(r[k]) for k in TIME_FIELDS)), [])
            matches = exact or frame_by_number.get(number, [])
            if not matches:
                orphan_rows += 1
                continue
            if len(matches) > 1:
                ambiguous_rows += 1
                continue
            i = matches[0]
            counts[i] += 1
            timestamp_mismatches += not bool(exact)
            if i in track.samples:
                track.duplicates.add(i)
            else:
                track.samples[i] = Sample(p, q, valid, r.get("segment_parent_id", ""))
        declared = expected_tracks(channel, metadata, assets, tracks)
        selected_key = {"markers": "selected_hand_markersets", "skeleton_segments": "selected_skeletons", "rigid_bodies": "selected_rigid_bodies"}.get(channel)
        expected_groups = set(metadata.get(selected_key, [])) if selected_key else set()
        unresolved = expected_groups - {g for g, _ in tracks}
        if unresolved:
            warnings.append(f"{channel}: 以下已选对象缺少描述和记录，无法确定预期槽位: {sorted(unresolved)}")
        if not path.exists() and (tracks or expected_groups):
            warnings.append(f"缺少已选通道文件 {path.name}")
        group_tracks = defaultdict(list)
        for track in tracks.values():
            group_tracks[track.group].append(track)
        channel_good = [0] * n
        channel_present = [0] * n
        channel_duplicates = [0] * n
        channel_measurements = defaultdict(list)
        auxiliary_counts = Counter()
        for group, members in sorted(group_tracks.items()):
            good, present, duplicate = [0] * n, [0] * n, [0] * n
            for track in sorted(members, key=lambda v: v.key):
                for i, sample in track.samples.items():
                    present[i] += 1
                    duplicate[i] += i in track.duplicates
                    good[i] += sample.valid and i not in track.duplicates
                usable = {i for i, v in track.samples.items() if v.valid and i not in track.duplicates}
                missing = n - len(track.samples)
                bad = [i for i in range(n) if i not in usable]
                longest = 0
                start = previous = None
                for i in bad + [n]:
                    if start is not None and (i != previous + 1 or i == n or numbers[i] != numbers[previous] + 1):
                        indices = range(start, previous + 1)
                        length = previous - start + 1
                        longest = max(longest, length)
                        events.append({"channel": channel, "group": group, "entity_id": track.key, "name": track.name,
                                       "start_frame": numbers[start], "end_frame": numbers[previous],
                                       "start_s": times[start], "last_unusable_s": times[previous], "frames": length,
                                       "nominal_duration_ms": length / rate * 1000 if rate else None,
                                       "missing_frames": sum(j not in track.samples for j in indices),
                                       "invalid_numeric_frames": sum(j in track.samples and not track.samples[j].valid for j in indices),
                                       "duplicate_frames": sum(j in track.duplicates for j in indices)})
                        start = None
                    if i != n:
                        if start is None:
                            start = i
                        previous = i
                steps, angles, speeds_receive, speeds_nominal, speeds_device = [], [], [], [], []
                sign_flips = freezes = 0
                for i in sorted(usable):
                    if i-1 not in usable or increments[i-1] != 1 or dt[i-1] <= 0:
                        continue
                    previous_sample, sample = track.samples[i-1], track.samples[i]
                    step = math.dist(sample.p, previous_sample.p)
                    steps.append(step)
                    speeds_receive.append(step / dt[i-1] / 1000)
                    if rate:
                        speeds_nominal.append(step * rate / 1000)
                    if device_time_unit and raw_steps[i-1] > 0:
                        speeds_device.append(step / (raw_steps[i-1] * factor) / 1000)
                    angle = None
                    if pose:
                        dot = sum(a*b for a, b in zip(sample.q, previous_sample.q)) / math.hypot(*sample.q) / math.hypot(*previous_sample.q)
                        sign_flips += dot < 0
                        angle = math.degrees(2 * math.acos(min(1.0, abs(dot))))
                        angles.append(angle)
                    freezes += sample.p == previous_sample.p and (not pose or sample.q == previous_sample.q or sample.q == tuple(-v for v in previous_sample.q))
                    if step > position_step_mm or (angle is not None and angle > angle_step_deg):
                        jumps.append({"channel": channel, "group": group, "entity_id": track.key, "name": track.name,
                                      "from_frame": numbers[i-1], "to_frame": numbers[i], "time_s": times[i],
                                      "step_mm": step, "angle_deg": angle,
                                      "position_threshold_exceeded": step > position_step_mm,
                                      "angle_threshold_exceeded": angle is not None and angle > angle_step_deg})
                info = {"channel": channel, "group": group, "entity_id": track.key, "name": track.name,
                        "rows": track.rows, "invalid_numeric_rows": track.invalid_rows,
                        "numeric_valid_pct": percent(track.rows-track.invalid_rows, track.rows),
                        "missing_frames": missing, "duplicate_frames": len(track.duplicates),
                        "usable_frames": len(usable), "usable_frame_pct": percent(len(usable), n),
                        "longest_unusable_frames": longest, "flag_mismatch_rows": track.flag_mismatches,
                        "position_step_mm": stats(steps), "angle_step_deg": stats(angles),
                        "speed_receive_m_s": stats(speeds_receive), "speed_nominal_m_s": stats(speeds_nominal),
                        "speed_device_m_s": stats(speeds_device), "quaternion_norm": stats(track.norms),
                        "quaternion_sign_flip_transitions": sign_flips, "exact_unchanged_transitions": freezes,
                        "auxiliary_fields": dict(track.auxiliary), "mean_error_raw": stats(track.errors),
                        "params_raw_counts": dict(track.params)}
                entity_rows.append(info)
                for metric, values in (("position_step_mm", steps), ("angle_step_deg", angles),
                                       ("speed_receive_m_s", speeds_receive), ("speed_nominal_m_s", speeds_nominal),
                                       ("speed_device_m_s", speeds_device), ("quaternion_norm", track.norms)):
                    channel_measurements[metric].extend(values)
                auxiliary_counts.update(track.auxiliary)
                if channel == "skeleton_segments":
                    lengths = defaultdict(list)
                    for i in sorted(usable):
                        sample = track.samples[i]
                        parent = tracks.get((group, sample.parent))
                        p_sample = parent.samples.get(i) if parent else None
                        if parent and p_sample and p_sample.valid and i not in parent.duplicates:
                            lengths[parent.name].append(math.dist(sample.p, p_sample.p))
                    for parent, values in lengths.items():
                        length_stats = stats(values)
                        bones.append({"group": group, "child_id": track.key, "child": track.name, "parent": parent,
                                      "length_raw_mm": length_stats,
                                      "cv_pct": percent(length_stats["std"], length_stats["mean"])})
            expected = len(members)
            group_rows.append({"channel": channel, "group": group, "expected_entities": expected,
                               "complete_frames": sum(v == expected for v in good),
                               "complete_frame_pct": percent(sum(v == expected for v in good), n),
                               "missing_slots": expected*n-sum(present),
                               "unusable_count_per_frame": dict(Counter(expected-v for v in good))})
            for i in range(n):
                channel_good[i] += good[i]
                channel_present[i] += present[i]
                channel_duplicates[i] += duplicate[i]
        expected = len(tracks)
        count_field = {"markers": "recorded_marker_count", "rigid_bodies": "recorded_rigid_body_count", "skeleton_segments": "recorded_skeleton_segment_count"}.get(channel)
        count_mismatches = sum(int(r[count_field]) != counts[i] for i, r in enumerate(frames) if count_field and r.get(count_field) is not None)
        expected_rows = metadata.get("rows", {}).get(channel)
        channel_info = {"file_exists": path.exists(), "rows": channel_rows,
                        "invalid_numeric_rows": invalid_rows,
                        "numeric_valid_pct": percent(channel_rows-invalid_rows, channel_rows),
                        "expected_entities": expected, "expectation_basis": "descriptions_and_observed" if declared else "observed_union",
                        "missing_slots": n*expected-sum(channel_present) if expected else None,
                        "duplicate_entity_frames": sum(channel_duplicates),
                        "complete_frames": sum(v == expected for v in channel_good) if expected and not unresolved else None,
                        "complete_frame_pct": percent(sum(v == expected for v in channel_good), n) if expected and not unresolved else None,
                        "orphan_rows": orphan_rows, "ambiguous_frame_rows": ambiguous_rows,
                        "timestamp_mismatch_rows": timestamp_mismatches,
                        "recorded_count_mismatch_frames": count_mismatches,
                        "metadata_row_count_matches": expected_rows == channel_rows if expected_rows is not None else None,
                        "flag_mismatch_rows": sum(v.flag_mismatches for v in tracks.values()),
                        "auxiliary_fields": dict(auxiliary_counts),
                        "continuity": {k: stats(v) for k, v in channel_measurements.items()}}
        summary["channels"][channel] = channel_info
        if expected and not declared:
            warnings.append(f"{channel}: 预期对象由全部已观测 ID 的并集推断；不能发现全程未出现的未知对象，刚体点索引也未必跨帧固定。")
        if any((invalid_rows, orphan_rows, ambiguous_rows, timestamp_mismatches, count_mismatches,
                channel_info["flag_mismatch_rows"], channel_info["duplicate_entity_frames"], channel_info["missing_slots"])):
            warnings.append(f"{channel}: 存在无效、缺失、重复或记录一致性问题，详见通道统计和 CSV。")
        if channel_info["metadata_row_count_matches"] is False:
            warnings.append(f"{channel}: metadata 行数与实际 CSV 不一致。")
        if any(v.auxiliary["mean_error_nonfinite_rows"] or v.auxiliary["mean_error_negative_rows"] or v.auxiliary["mean_error_extreme_rows"] for v in tracks.values()):
            warnings.append(f"{channel}: mean_error 存在非有限、负数或超阈值记录；辅助字段不用于判定姿态有效。")
        for i in range(n):
            frame_rows.append({"frame_index": i, "frame_no": numbers[i], "time_s": times[i], "channel": channel,
                               "rows": counts[i], "expected_entities": expected,
                               "missing_slots": expected-channel_present[i], "unusable_slots": expected-channel_good[i],
                               "duplicate_entities": channel_duplicates[i]})
        if expected:
            plot_series[channel] = [expected-v for v in channel_good]
    summary["entities"] = entity_rows
    summary["groups"] = group_rows
    summary["bone_lengths"] = bones
    summary["unusable_events"] = len(events)
    summary["continuity_events"] = len(jumps)
    if jumps:
        warnings.append(f"存在 {len(jumps)} 条位移或角差超阈值事件，请结合动作复核，不自动判为错误。")
    summary["frame_integrity"]["metadata_frame_count_matches"] = metadata.get("rows", {}).get("frames") == n if "frames" in metadata.get("rows", {}) else None
    if summary["frame_integrity"]["metadata_frame_count_matches"] is False:
        warnings.append("metadata 帧数与 nokov_frames.csv 不一致。")
    output.mkdir(parents=True, exist_ok=False)
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    entity_flat = []
    for r in entity_rows:
        flat = {k: v for k, v in r.items() if not isinstance(v, dict)}
        for key in ("position_step_mm", "angle_step_deg", "speed_receive_m_s", "speed_nominal_m_s", "speed_device_m_s", "quaternion_norm"):
            flat.update({f"{key}_{k}": v for k, v in r[key].items()})
        flat.update(r["auxiliary_fields"])
        entity_flat.append(flat)
    entity_columns = list(dict.fromkeys(k for r in entity_flat for k in r)) or ["channel", "group", "entity_id", "name"]
    write_csv(output / "entities.csv", entity_columns, entity_flat)
    write_csv(output / "unusable_events.csv", ["channel", "group", "entity_id", "name", "start_frame", "end_frame", "start_s", "last_unusable_s", "frames", "nominal_duration_ms", "missing_frames", "invalid_numeric_frames", "duplicate_frames"], events)
    write_csv(output / "continuity_events.csv", ["channel", "group", "entity_id", "name", "from_frame", "to_frame", "time_s", "step_mm", "angle_deg", "position_threshold_exceeded", "angle_threshold_exceeded"], jumps)
    write_csv(output / "frames.csv", ["frame_index", "frame_no", "time_s", "channel", "rows", "expected_entities", "missing_slots", "unusable_slots", "duplicate_entities"], frame_rows)
    write_csv(output / "bone_lengths.csv", ["group", "child_id", "child", "parent", "count", "mean", "std", "min", "max", "cv_pct"], [{k: v for k, v in r.items() if k != "length_raw_mm"} | {k: r["length_raw_mm"][k] for k in ("count", "mean", "std", "min", "max")} for r in bones])
    (output / "report.html").write_text(render_report(summary, events, jumps, times, dt, plot_series), encoding="utf-8")
    return summary


def display(value):
    if value is None:
        return "—"
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def table(headers, values):
    esc = lambda v: html.escape(display(v))
    return "<table><thead><tr>" + "".join(f"<th>{esc(v)}</th>" for v in headers) + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in values) + "</tbody></table>"


def chart(title, times, values):
    # Per-bin minima/maxima preserve isolated missing points and timing spikes.
    bins = defaultdict(list)
    for i, (t, v) in enumerate(zip(times, values)):
        if math.isfinite(v):
            bins[min(799, i*800//max(1, len(values)))].append((t, v))
    maximum = max((v for pairs in bins.values() for _, v in pairs), default=1) or 1
    marks = []
    for col, pairs in bins.items():
        lo, hi = min(v for _, v in pairs), max(v for _, v in pairs)
        x = 60 + col
        marks.append(f'<line x1="{x}" x2="{x}" y1="{160-hi/maximum*120:.2f}" y2="{160-lo/maximum*120+1:.2f}" stroke="#2478a9" stroke-width="1.5"/>')
    return f'<figure><figcaption>{html.escape(title)}</figcaption><svg viewBox="0 0 900 200" role="img" aria-label="{html.escape(title, quote=True)}"><path d="M60 40V161H860" fill="none" stroke="#8393a5"/><text x="0" y="44">{maximum:.2f}</text><text x="30" y="164">0</text>{"".join(marks)}<text x="60" y="190">{times[0] if times else 0:.2f} s</text><text x="775" y="190">{times[-1] if times else 0:.2f} s</text></svg></figure>'


def render_report(summary, events, jumps, times, dt, plot_series):
    esc = html.escape
    overview = table(["通道", "行数", "数值有效率 %", "预期对象数", "缺失槽位", "整帧完整率 %"], [(k, v["rows"], v["numeric_valid_pct"], v["expected_entities"], v["missing_slots"], v["complete_frame_pct"]) for k, v in summary["channels"].items()])
    groups = table(["通道", "对象组", "预期点/段/刚体数", "完整帧数", "完整率 %", "缺失槽位"], [(r["channel"], r["group"], r["expected_entities"], r["complete_frames"], r["complete_frame_pct"], r["missing_slots"]) for r in summary["groups"]])
    continuity = table(["通道", "位移 P50 / P99 / max (mm)", "角差 P99 / max (°)", "mean_error 非有限 / 负数 / 超阈值"], [
        (k, " / ".join(display(v["continuity"].get("position_step_mm", {}).get(p)) for p in ("p50", "p99", "max")),
         " / ".join(display(v["continuity"].get("angle_step_deg", {}).get(p)) for p in ("p99", "max")),
         " / ".join(str(v["auxiliary_fields"].get(p, 0)) for p in ("mean_error_nonfinite_rows", "mean_error_negative_rows", "mean_error_extreme_rows")))
        for k, v in summary["channels"].items() if v["rows"]])
    consistency = table(["通道", "标志不一致行", "时间不一致行", "无对应帧的行", "无法唯一匹配帧的行", "重复 ID 槽位", "帧内计数不符帧数"], [
        (k, *(v[p] for p in ("flag_mismatch_rows", "timestamp_mismatch_rows", "orphan_rows", "ambiguous_frame_rows", "duplicate_entity_frames", "recorded_count_mismatch_frames")))
        for k, v in summary["channels"].items() if v["rows"] or v["expected_entities"]])
    worst = sorted(summary["entities"], key=lambda r: (r["usable_frame_pct"], -r["longest_unusable_frames"]))[:40]
    entities = table(["通道 / 组", "点/段/刚体", "无效记录", "缺失帧", "重复帧", "可用帧 %", "最长不可用帧", "位移最大 mm", "角差最大 °"], [(r["channel"]+" / "+r["group"], r["name"], r["invalid_numeric_rows"], r["missing_frames"], r["duplicate_frames"], r["usable_frame_pct"], r["longest_unusable_frames"], r["position_step_mm"]["max"], r["angle_step_deg"]["max"]) for r in worst])
    event_table = table(["组 / 名称", "帧号范围", "起止秒", "不可用帧", "其中缺行", "其中无效", "名义时长 ms"], [(r["group"]+" / "+r["name"], f'{r["start_frame"]}—{r["end_frame"]}', f'{r["start_s"]:.3f}—{r["last_unusable_s"]:.3f}', r["frames"], r["missing_frames"], r["invalid_numeric_frames"], r["nominal_duration_ms"]) for r in sorted(events, key=lambda r: -r["frames"])[:40]])
    jump_table = table(["组 / 名称", "到达帧", "相对秒", "位移 mm", "角差 °"], [(r["group"]+" / "+r["name"], r["to_frame"], r["time_s"], r["step_mm"], r["angle_deg"]) for r in sorted(jumps, key=lambda r: -max(r["step_mm"]/summary["thresholds"]["position_step_mm"], (r["angle_deg"] or 0)/summary["thresholds"]["angle_step_deg"]))[:40]])
    timing = table(["指标", "结果"], [("接收间隔 ms：P50 / P95 / P99 / max", " / ".join(display(summary["timing"]["receive_interval_ms"][k]) for k in ("p50", "p95", "p99", "max"))), ("原始帧号缺口 / 重复行 / 重置", " / ".join(str(summary["frame_integrity"][k]) for k in ("source_missing_frame_numbers", "repeated_frame_number_rows", "frame_number_resets"))), ("采集端队列丢帧 / 回调错误", " / ".join(display(summary["recorder_counters"][k]) for k in ("queue_dropped_frames", "callback_errors"))), ("设备时间单位（显式参数）", summary["timing"]["device_time_unit"]), ("采集状态 / 模拟数据", f'{summary["capture_status"]} / {summary["simulated"]}')])
    charts = chart("接收帧间隔（ms）；每个显示分箱保留最小值与最大值", times[1:], [v*1000 for v in dt])
    charts += "".join(chart(f"{k}：每帧不可用槽位数", times, values) for k, values in plot_series.items())
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>NOKOV 采集质量报告</title><style>body{{font:15px/1.75 system-ui,sans-serif;background:#f2f6fa;color:#203348;margin:0}}main{{max-width:1200px;margin:24px auto;padding:30px;background:white}}h1{{font-size:27px}}h2{{font-size:21px;margin-top:30px}}table{{border-collapse:collapse;width:100%;font-size:13px;margin:16px 0}}td,th{{border:1px solid #dce4ed;padding:8px;text-align:left;overflow-wrap:anywhere}}th{{background:#eaf1f8}}svg{{width:100%;font:12px system-ui}}figure{{margin:20px 0}}.notice{{background:#fff3da;padding:16px}}code{{background:#edf2f8}}a{{color:#176498}}@media(max-width:700px){{main{{padding:12px}}table{{display:block;overflow:auto}}}}</style><main>
<h1>NOKOV 采集质量报告</h1><p>{esc(summary['source'])}</p><p>帧数：{summary['frames']}；接收跨度：{display(summary['duration_receive_s'])} s；接收平均帧率：{display(summary['receive_frame_rate_hz'])} Hz；名义帧率：{display(summary['nominal_frame_rate_hz'])} Hz。</p>
<p class="notice">本报告分别检查记录完整性、数值有效性和连续性。没有外部真值，不能由高有效率推断高定位精度；异常事件是复核线索。</p>
<h2>通道与分组统计</h2>{overview}{groups}
<p>数值有效率 = 通过数值检查的记录数 / 实际记录数，重复和孤立记录也计入记录分母。可用槽位要求帧内该 ID 恰有一条记录且数值有效；缺行、重复、无效均算不可用。整帧完整率 = 所有预期槽位都可用的帧数 / 帧数；没有对象时显示“—”。预期范围优先采用选中对象描述，并合并实际出现的 ID；仅能推断范围时会提示。全部统计基于已记录帧，源端丢失帧另列。</p>
<h2>检查提示</h2><ul>{''.join('<li>'+esc(w)+'</li>' for w in summary['warnings']) or '<li>当前检查未产生提示；请同时阅读统计和适用边界。</li>'}</ul>
<h2>连续性与辅助字段汇总</h2>{continuity}<p>mean_error 超阈值指原值绝对值超过 {summary['thresholds']['mean_error_abs_limit_raw']}，不包含对数值有效标志的修改。</p>
<h2>记录一致性</h2>{consistency}
<h2>时间与帧号</h2>{timing}<p>相对时间使用 receive_perf_ns。接收速度容易受调度抖动影响；另列名义帧率速度。仅在指定 --device-time-unit 时计算设备时间速度与时钟差，时钟差不是单向延迟。sdk_latency_s 保留原值，不按列名认定单位。</p>
<h2>逐对象统计（最多展示 40 项；完整结果见 CSV / JSON）</h2>{entities}
<h2>连续不可用事件（共 {len(events)} 条，展示最长 40 条）</h2>{event_table}<p>同一时段不同点分别计事件。缺失时长按事件帧数 / 名义帧率；起止秒对应首末采样。缺号或重置处切断事件，不补造源端未记录的帧。</p>
<h2>位移 / 角差复核事件（共 {len(jumps)} 条，展示阈值比最大的 40 条）</h2>{jump_table}<p>阈值：位移 {summary['thresholds']['position_step_mm']} mm/帧，角差 {summary['thresholds']['angle_step_deg']}°/帧。只比较连续帧号、正时间间隔、相邻且可用的同一对象；不跨缺失插值。角差使用归一化四元数 2·acos(|dot|)，消除 q 与 −q 的等价符号。</p>
<h2>诊断图</h2>{charts}<h2>判定规则与限制</h2><p>点位置：每轴有限且绝对值 &lt; 1,000,000；原点有效。姿态还要求四元数有限且 0.5 &lt; 模长 &lt; 1.5。规则直接复用采集程序，并核对 CSV valid/valid_numeric；两者不一致会单独计数。mean_error 单独统计非有限、负数及绝对值超阈值记录；params 仅保留分布。</p><ul>{''.join('<li>'+esc(v)+'</li>' for v in LIMITATIONS)}</ul>
<h2>完整结果下载</h2><p>{' · '.join('<a href="'+name+'">'+name+'</a>' for name in ('summary.json','entities.csv','frames.csv','unusable_events.csv','continuity_events.csv','bone_lengths.csv'))}</p></main></html>'''


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线分析 NOKOV 手部、骨骼、刚体与刚体标记点质量；仅使用标准库。")
    parser.add_argument("capture_directory", type=Path, help="session 目录或其 nokov 子目录")
    parser.add_argument("--output", type=Path, help="新的输出目录；默认 session/quality_analysis，不覆盖已有结果")
    parser.add_argument("--frame-rate", type=float, help="覆盖描述帧率，用于名义速度、事件时长和接收间隔检查")
    parser.add_argument("--position-step-mm", type=float, default=50, help="单帧位移复核阈值，默认 50 mm")
    parser.add_argument("--angle-step-deg", type=float, default=20, help="单帧姿态角差复核阈值，默认 20 度")
    parser.add_argument("--device-time-unit", choices=("s", "ms", "us", "ns"), help="确认 SDK 时间单位后显式指定；默认不换算")
    parser.add_argument("--mean-error-limit", type=float, default=1e6, help="mean_error 原值的绝对值复核阈值，默认 1e6")
    args = parser.parse_args(argv)
    try:
        result = analyze(args.capture_directory, args.output, frame_rate=args.frame_rate,
                         position_step_mm=args.position_step_mm, angle_step_deg=args.angle_step_deg,
                         device_time_unit=args.device_time_unit, mean_error_limit=args.mean_error_limit)
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
        print(f"[FAIL] 质量分析失败: {exc}", file=sys.stderr)
        return 2
    source = Path(result["source"])
    destination = args.output.expanduser().resolve() if args.output else default_output(source)
    print(f"Frames: {result['frames']} | duration: {result['duration_receive_s']:.3f}s")
    for channel, info in result["channels"].items():
        print(f"{channel}: rows={info['rows']} numeric_valid_pct={display(info['numeric_valid_pct'])} complete_frame_pct={display(info['complete_frame_pct'])}")
    print(f"Report: {destination / 'report.html'}")
    print(f"Warnings: {len(result['warnings'])} | unusable events: {result['unusable_events']} | continuity events: {result['continuity_events']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
