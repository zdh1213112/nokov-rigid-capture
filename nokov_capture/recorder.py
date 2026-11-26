"""Copy native frame data in callbacks; write CSV outside the receive thread."""

from __future__ import annotations

import csv
from contextlib import ExitStack
import json
import math
from pathlib import Path
import queue
import threading
import time
from typing import Any

from .sdk import decode_name


FRAME_FIELDS = (
    "frame_no", "device_timestamp_raw", "timecode", "timecode_subframe",
    "receive_perf_ns", "receive_unix_ns", "sdk_latency_s", "marker_set_count",
    "rigid_body_count", "skeleton_count", "unidentified_marker_count",
    "recorded_rigid_body_count",
    "recorded_marker_count", "recorded_skeleton_segment_count",
)
RIGID_FIELDS = (
    "frame_no", "device_timestamp_raw", "receive_perf_ns", "receive_unix_ns",
    "sdk_latency_s", "rigid_body_id", "rigid_body_name", "valid_numeric",
    "x_mm", "y_mm", "z_mm", "qx", "qy", "qz", "qw", "mean_error", "params",
)
MARKER_FIELDS = (
    "frame_no", "device_timestamp_raw", "receive_perf_ns", "receive_unix_ns",
    "rigid_body_id", "rigid_body_name", "marker_index", "marker_id", "valid",
    "x_mm", "y_mm", "z_mm", "size_mm",
)
HAND_MARKER_FIELDS = (
    "frame_no", "device_timestamp_raw", "receive_perf_ns", "receive_unix_ns",
    "sdk_latency_s", "markerset_name", "marker_index", "marker_name", "valid",
    "x_mm", "y_mm", "z_mm",
)
SKELETON_FIELDS = (
    "frame_no", "device_timestamp_raw", "receive_perf_ns", "receive_unix_ns",
    "sdk_latency_s", "skeleton_id", "skeleton_name", "segment_id", "segment_name",
    "segment_parent_id", "valid_numeric", "x_mm", "y_mm", "z_mm",
    "qx", "qy", "qz", "qw", "mean_error", "params",
)
CSV_FILES = {
    "frames": ("nokov_frames.csv", FRAME_FIELDS),
    "rigid_bodies": ("nokov_rigid_bodies.csv", RIGID_FIELDS),
    "rigid_markers": ("nokov_rigid_body_markers.csv", MARKER_FIELDS),
    "markers": ("nokov_markers.csv", HAND_MARKER_FIELDS),
    "skeleton_segments": ("nokov_skeleton_segments.csv", SKELETON_FIELDS),
}
STOP = object()


def valid_position(values: tuple) -> bool:
    # Zero is a valid world position, including the origin.
    return all(math.isfinite(v) and abs(v) < 1_000_000 for v in values)


def valid_pose(values: tuple) -> bool:
    if not valid_position(values[:3]) or not all(math.isfinite(v) for v in values[3:]):
        return False
    norm = math.sqrt(sum(v * v for v in values[3:]))
    return 0.5 < norm < 1.5


def snapshot_frame(frame: Any, names: dict[int, str], selected: set[int],
                   include_markers: bool = True, marker_sets: dict | None = None,
                   skeletons: dict | None = None) -> dict:
    common = {
        "frame_no": int(frame.iFrame),
        "device_timestamp_raw": int(frame.iTimeStamp),
        "receive_perf_ns": time.perf_counter_ns(),
        "receive_unix_ns": time.time_ns(),
        "sdk_latency_s": float(frame.fLatency),
    }
    rigid_rows, marker_rows = [], []
    for index in range(int(frame.nRigidBodies)):
        body = frame.RigidBodies[index]
        body_id = int(body.ID)
        if body_id not in selected:
            continue
        name = names[body_id]
        values = tuple(float(getattr(body, key)) for key in ("x", "y", "z", "qx", "qy", "qz", "qw"))
        rigid_rows.append({
            **common, "rigid_body_id": body_id, "rigid_body_name": name,
            "valid_numeric": int(valid_pose(values)),
            **dict(zip(("x_mm", "y_mm", "z_mm", "qx", "qy", "qz", "qw"), values)),
            "mean_error": float(body.MeanError), "params": int(body.params),
        })
        if include_markers and body.Markers:
            for marker_index in range(int(body.nMarkers)):
                point = tuple(float(body.Markers[marker_index][axis]) for axis in range(3))
                marker_rows.append({
                    **{key: value for key, value in common.items() if key != "sdk_latency_s"},
                    "rigid_body_id": body_id, "rigid_body_name": name,
                    "marker_index": marker_index,
                    "marker_id": int(body.MarkerIDs[marker_index]) if body.MarkerIDs else "",
                    "valid": int(valid_position(point)),
                    "x_mm": point[0], "y_mm": point[1], "z_mm": point[2],
                    "size_mm": float(body.MarkerSizes[marker_index]) if body.MarkerSizes else "",
                })
    hand_rows, skeleton_rows = [], []
    if marker_sets:
        for index in range(int(frame.nMarkerSets)):
            marker_set = frame.MocapData[index]
            name = decode_name(marker_set.szName)
            if name not in marker_sets or not marker_set.Markers:
                continue
            marker_names = marker_sets[name]
            for marker_index in range(int(marker_set.nMarkers)):
                point = tuple(float(marker_set.Markers[marker_index][axis]) for axis in range(3))
                hand_rows.append({
                    **common, "markerset_name": name, "marker_index": marker_index,
                    "marker_name": (marker_names[marker_index] if marker_index < len(marker_names)
                                    else f"marker_{marker_index:02d}"),
                    "valid": int(valid_position(point)),
                    "x_mm": point[0], "y_mm": point[1], "z_mm": point[2],
                })
    if skeletons:
        for index in range(int(frame.nSkeletons)):
            skeleton = frame.Skeletons[index]
            skeleton_id = int(skeleton.skeletonID)
            if skeleton_id not in skeletons:
                continue
            description = skeletons[skeleton_id]
            for segment_index in range(int(skeleton.nRigidBodies)):
                segment = skeleton.RigidBodyData[segment_index]
                segment_id = int(segment.ID)
                values = tuple(float(getattr(segment, key))
                               for key in ("x", "y", "z", "qx", "qy", "qz", "qw"))
                skeleton_rows.append({
                    **common, "skeleton_id": skeleton_id, "skeleton_name": description["name"],
                    "segment_id": segment_id,
                    "segment_name": description["segments"].get(segment_id, f"id:{segment_id}"),
                    "segment_parent_id": description.get("parent_ids", {}).get(segment_id, ""),
                    "valid_numeric": int(valid_pose(values)),
                    **dict(zip(("x_mm", "y_mm", "z_mm", "qx", "qy", "qz", "qw"), values)),
                    "mean_error": float(segment.MeanError), "params": int(segment.params),
                })
    return {
        "frames": [{
            **common, "timecode": int(frame.Timecode),
            "timecode_subframe": int(frame.TimecodeSubframe),
            "marker_set_count": int(frame.nMarkerSets),
            "rigid_body_count": int(frame.nRigidBodies),
            "skeleton_count": int(frame.nSkeletons),
            "unidentified_marker_count": int(frame.nOtherMarkers),
            "recorded_rigid_body_count": len(rigid_rows),
            "recorded_marker_count": len(hand_rows),
            "recorded_skeleton_segment_count": len(skeleton_rows),
        }],
        "rigid_bodies": rigid_rows, "rigid_markers": marker_rows,
        "markers": hand_rows, "skeleton_segments": skeleton_rows,
    }


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def claim_output(output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    lock = output / ".capture.lock"
    try:
        with lock.open("x", encoding="utf-8") as stream:
            stream.write(f"created_unix_ns={time.time_ns()}\n")
    except FileExistsError as exc:
        raise RuntimeError(f"Output is already locked: {output}. Choose a new session.") from exc
    if any(path != lock for path in output.iterdir()):
        lock.unlink()
        raise RuntimeError(f"Output is not empty: {output}. Choose a new session; existing recordings are preserved.")
    return lock


class CsvWriter(threading.Thread):
    def __init__(self, output: Path, packets: queue.Queue, flush_interval: float):
        super().__init__(name="nokov-csv-writer", daemon=True)
        self.output, self.packets, self.flush_interval = output, packets, flush_interval
        self.ready = threading.Event()
        self.error: Exception | None = None
        self.counts = dict.fromkeys(CSV_FILES, 0)
        self.body_rows: dict[str, int] = {}
        self.invalid_rows: dict[str, int] = {}
        self.marker_set_rows: dict[str, int] = {}
        self.skeleton_rows: dict[str, int] = {}
        self.invalid_marker_rows: dict[str, int] = {}
        self.invalid_segment_rows: dict[str, int] = {}

    def run(self) -> None:
        try:
            with ExitStack() as stack:
                streams, writers = {}, {}
                for key, (filename, fields) in CSV_FILES.items():
                    stream = stack.enter_context((self.output / filename).open("x", encoding="utf-8-sig", newline=""))
                    writers[key] = csv.DictWriter(stream, fieldnames=fields)
                    writers[key].writeheader()
                    stream.flush()
                    streams[key] = stream
                self.ready.set()
                last_flush = time.monotonic()
                while True:
                    try:
                        packet = self.packets.get(timeout=0.1)
                    except queue.Empty:
                        packet = None
                    if packet is STOP:
                        break
                    if packet is not None:
                        for key, writer in writers.items():
                            writer.writerows(packet[key])
                            self.counts[key] += len(packet[key])
                        for row in packet["rigid_bodies"]:
                            name = row["rigid_body_name"]
                            self.body_rows[name] = self.body_rows.get(name, 0) + 1
                            self.invalid_rows[name] = self.invalid_rows.get(name, 0) + (1 - row["valid_numeric"])
                        for key, name_field, valid_field, counts, invalid in (
                            ("markers", "markerset_name", "valid", self.marker_set_rows, self.invalid_marker_rows),
                            ("skeleton_segments", "skeleton_name", "valid_numeric", self.skeleton_rows, self.invalid_segment_rows),
                        ):
                            for row in packet[key]:
                                name = row[name_field]
                                counts[name] = counts.get(name, 0) + 1
                                invalid[name] = invalid.get(name, 0) + (1 - row[valid_field])
                    if time.monotonic() - last_flush >= self.flush_interval:
                        for stream in streams.values():
                            stream.flush()
                        last_flush = time.monotonic()
        except Exception as exc:
            self.error = exc
        finally:
            self.ready.set()


class Recorder:
    def __init__(self, queue_size: int, include_markers: bool):
        self.packets: queue.Queue = queue.Queue(maxsize=queue_size)
        self.include_markers = include_markers
        self.names: dict[int, str] = {}
        self.selected: set[int] = set()
        self.marker_sets: dict[str, list[str]] = {}
        self.skeletons: dict[int, dict] = {}
        self.accepting = False
        self.lock = threading.Lock()
        self.previous_frame: int | None = None
        self.last_frame_perf_ns: int | None = None
        self.stats = {
            "received_frames": 0, "enqueued_frames": 0, "queue_dropped_frames": 0,
            "source_frame_gaps": 0, "frame_number_resets": 0,
            "duplicate_frames": 0, "callback_errors": 0,
            "last_callback_error": None,
        }

    def on_frame(self, frame: Any) -> None:
        # All ctypes-backed values are copied before returning to the SDK;
        # queued packets contain only Python values, never native pointers.
        with self.lock:
            if not self.accepting:
                return
            try:
                frame_no = int(frame.iFrame)
                if self.previous_frame == frame_no:
                    self.stats["duplicate_frames"] += 1
                    return
                self.last_frame_perf_ns = time.perf_counter_ns()
                if self.previous_frame is not None:
                    delta = frame_no - self.previous_frame
                    self.stats["source_frame_gaps"] += max(0, delta - 1)
                    self.stats["frame_number_resets"] += int(delta < 0)
                self.previous_frame = frame_no
                self.stats["received_frames"] += 1
                packet = snapshot_frame(frame, self.names, self.selected, self.include_markers,
                                        self.marker_sets, self.skeletons)
                try:
                    self.packets.put_nowait(packet)
                    self.stats["enqueued_frames"] += 1
                except queue.Full:
                    self.stats["queue_dropped_frames"] += 1
            except Exception as exc:
                self.stats["callback_errors"] += 1
                self.stats["last_callback_error"] = f"{type(exc).__name__}: {exc}"

    def stop(self) -> None:
        with self.lock:
            self.accepting = False


def finish_writer(writer: CsvWriter, packets: queue.Queue) -> None:
    # A failed writer cannot drain a full queue: never block forever on put().
    while writer.is_alive():
        try:
            packets.put(STOP, timeout=0.1)
            break
        except queue.Full:
            continue
    writer.join()
