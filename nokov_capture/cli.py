"""Command-line entry points for capture, asset discovery and diagnostics."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import re
import signal
import sys
import threading
import time

from . import __version__
from .recorder import CSV_FILES, CsvWriter, Recorder, claim_output, finish_writer, write_json
from .sdk import LiveSource, load_sdk
from .simulation import SimulatedSource


STREAM_HINT = (
    "No new mocap frames arrived. In XINGYING Data Broadcast, select the NIC "
    "on the capture machine's network, enable Use SDK and start Live/Play. "
    "Check routing, UDP firewall rules and multicast support. For capture on "
    "the same Linux host, try disabling SDK, selecting Unicast, then enabling "
    "SDK and restarting Live/Play."
)


def nonnegative(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("must be a finite non-negative number")
    return number


def positive(value: str) -> float:
    number = nonnegative(value)
    if number == 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return number


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Record NOKOV rigid-body poses to CSV.")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("capture", "record poses and timing data"),
        ("list", "list the exact rigid-body names in the live scene"),
        ("doctor", "check SDK loading and live streaming"),
    ):
        sub = subparsers.add_parser(command, help=help_text)
        sub.add_argument("--server", default="10.1.1.198", help="XINGYING server IP (default: %(default)s)")
        sub.add_argument("--sdk-wheel", type=Path, help="use this vendor wheel instead of an installed SDK")
        sub.add_argument("--multicast-address", help="optional SDK multicast group override")
        sub.add_argument("--simulate", action="store_true", help="use synthetic data; no SDK or hardware needed")
        if command == "capture":
            destination = sub.add_mutually_exclusive_group()
            destination.add_argument("--session", help="session folder name; default: current date/time")
            destination.add_argument("--output", type=Path, help="explicit, empty output directory")
            sub.add_argument("--output-root", type=Path, default=Path("sessions"))
            sub.add_argument("--rigid-body", "--head-rigidbody", action="append", default=[], metavar="NAME",
                             help="exact body name; repeat to select several; omitted = all described bodies")
            sub.add_argument("--mode", choices=("rigid", "multi-rigid"),
                             help="compatibility with the original Linux command; both capture rigid bodies")
            sub.add_argument("--duration", type=nonnegative, default=0.0, help="seconds; 0 = until Ctrl+C (default)")
            sub.add_argument("--start-delay", type=nonnegative, default=0.0)
            sub.add_argument("--queue-size", type=positive_int, default=1024)
            sub.add_argument("--flush-interval", type=positive, default=1.0, help="CSV flush interval in seconds")
            sub.add_argument("--stream-timeout", type=nonnegative, default=10.0,
                             help="fail after this many seconds without new frames; 0 disables")
            sub.add_argument("--no-markers", action="store_true", help="omit rigid-body marker rows")
            sub.add_argument("--rate", type=positive, default=100.0, help="synthetic frame rate; only used with --simulate")
        elif command == "list":
            sub.add_argument("--output", type=Path, help="optionally save asset descriptions as JSON")
        else:
            sub.add_argument("--skip-live", action="store_true", help="only check SDK loading; do not connect")
            sub.add_argument("--stream-timeout", type=positive, default=5.0)
    return parser


def make_source(args: argparse.Namespace):
    if args.simulate:
        names = list(dict.fromkeys(getattr(args, "rigid_body", [])))
        return SimulatedSource(names, getattr(args, "rate", 100.0))
    return LiveSource(args.server, args.sdk_wheel, args.multicast_address)


def run_list(args: argparse.Namespace) -> int:
    source = make_source(args)
    try:
        descriptions = source.connect(lambda _frame: None)
        print(json.dumps(descriptions, ensure_ascii=False, indent=2))
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            write_json(args.output, descriptions)
            print(f"Saved: {args.output.resolve()}")
        if not descriptions["rigid_bodies"]:
            raise RuntimeError("No rigid bodies are described. Create/enable rigid bodies in XINGYING first.")
        return 0
    finally:
        source.close()


def run_doctor(args: argparse.Namespace) -> int:
    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    if args.skip_live:
        if args.simulate:
            print("[OK] Simulation requires only the Python standard library.")
            return 0
        sdk = load_sdk(args.sdk_wheel)
        client = sdk.PySDKClient()
        try:
            print("[OK] Native SDK version: " + ".".join(str(v) for v in client.PyNokovVersion()))
        finally:
            del client
        return 0
    source = make_source(args)
    received = threading.Event()
    try:
        descriptions = source.connect(lambda _frame: received.set())
        source.start()
        print(json.dumps(descriptions, ensure_ascii=False, indent=2))
        if not received.wait(args.stream_timeout):
            raise RuntimeError(STREAM_HINT)
        print("[OK] Connected and received a mocap frame.")
        if not descriptions["rigid_bodies"]:
            raise RuntimeError("Streaming works, but no rigid bodies are described.")
        return 0
    finally:
        source.close()


def output_directory(args: argparse.Namespace) -> Path:
    if args.output:
        return args.output.expanduser().resolve()
    session = args.session or datetime.now().strftime("session_%Y%m%d_%H%M%S_%f")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", session):
        raise ValueError("Session must start with a letter/digit and contain only letters, digits, '.', '_' or '-'.")
    return (args.output_root.expanduser() / session / "nokov").resolve()


def run_capture(args: argparse.Namespace) -> int:
    output = output_directory(args)
    if output.exists() and any(output.iterdir()):
        raise RuntimeError(f"Output is not empty: {output}. Choose a new session.")
    if any(not name.strip() for name in args.rigid_body):
        raise ValueError("Rigid-body names must not be empty.")
    recorder = Recorder(args.queue_size, not args.no_markers)
    source = make_source(args)
    try:
        descriptions = source.connect(recorder.on_frame)
        recorder.names = descriptions["rigid_bodies"]
        requested = list(dict.fromkeys(args.rigid_body))
        missing = [name for name in requested if name not in recorder.names.values()]
        if missing:
            raise RuntimeError(f"Rigid bodies not found: {missing}. Available: {list(recorder.names.values())}. Run 'list' first.")
        recorder.selected = {key for key, name in recorder.names.items() if not requested or name in requested}
        if not recorder.selected:
            raise RuntimeError("No rigid bodies available. Create/enable rigid bodies in XINGYING first.")
        selected_names = [name for key, name in recorder.names.items() if key in recorder.selected]
        if args.simulate:
            print("[SIMULATION] Synthetic data; this is not a hardware capture.")
        print(f"Selected rigid bodies: {', '.join(selected_names)}")
        if args.start_delay:
            print(f"Starting in {args.start_delay:g} seconds...")
            time.sleep(args.start_delay)
        return record_connected(args, source, recorder, descriptions, selected_names, output)
    finally:
        recorder.stop()
        source.close()


def record_connected(args, source, recorder, descriptions, selected_names, output) -> int:
    lock_path = claim_output(output)
    writer = CsvWriter(output, recorder.packets, args.flush_interval)
    stopped = threading.Event()
    previous_handlers = {}
    metadata_path = output / "capture_metadata.json"
    started_perf_ns, started_unix_ns = time.perf_counter_ns(), time.time_ns()
    metadata = {
        "schema": "nokov_rigid_capture_metadata_v1", "recorder_version": __version__,
        "status": "recording", "simulated": args.simulate,
        "server": None if args.simulate else args.server,
        "sdk_version": source.version, "started_unix_ns": started_unix_ns,
        "position_unit": "mm", "quaternion_order": "xyzw",
        "coordinate_frame": "XINGYING configured rigid-body coordinate frame (unchanged)",
        "device_timestamp_unit": "unknown; preserved as raw SDK integer",
        "hardware_synchronized": False,
        "selected_rigid_bodies": selected_names,
        "frame_rate_hz_from_description": descriptions["frame_rate_hz"],
        "requested_duration_s": args.duration, "queue_size": args.queue_size,
        "include_rigid_markers": not args.no_markers,
        "files": {key: filename for key, (filename, _fields) in CSV_FILES.items()},
        "notes": ["CSV capture is independent of XINGYING CAP recording.",
                  "valid_numeric checks values only; params is preserved without interpreting tracking bits."],
    }
    reason, error = "duration_elapsed", None

    def request_stop(signum, _frame):
        nonlocal reason
        reason = signal.Signals(signum).name
        stopped.set()

    try:
        write_json(output / "asset_descriptions.json", descriptions)
        write_json(metadata_path, metadata)
        writer.start()
        if not writer.ready.wait(5) or writer.error:
            raise RuntimeError(f"CSV writer could not start: {writer.error}")
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[sig] = signal.signal(sig, request_stop)
        started_perf_ns, started_unix_ns = time.perf_counter_ns(), time.time_ns()
        metadata["started_unix_ns"] = started_unix_ns
        recorder.accepting = True
        source.start()
        print(f"Recording: {output}\nPress Ctrl+C to stop and flush CSV files.", flush=True)
        next_progress = time.monotonic() + 1
        while not stopped.wait(0.05):
            now = time.perf_counter_ns()
            elapsed = (now - started_perf_ns) / 1e9
            if writer.error:
                raise RuntimeError(f"CSV writer failed: {writer.error}")
            if recorder.stats["callback_errors"]:
                raise RuntimeError(f"SDK frame decoding failed: {recorder.stats['last_callback_error']}")
            last_frame = recorder.last_frame_perf_ns or started_perf_ns
            if args.stream_timeout and (now - last_frame) / 1e9 >= args.stream_timeout:
                reason = "stream_timeout"
                raise RuntimeError(STREAM_HINT)
            if args.duration and elapsed >= args.duration:
                break
            if time.monotonic() >= next_progress:
                print(f"{elapsed:6.1f}s | frames={writer.counts['frames']} "
                      f"source_gaps={recorder.stats['source_frame_gaps']} "
                      f"queue_drops={recorder.stats['queue_dropped_frames']}", flush=True)
                next_progress = time.monotonic() + 1
    except KeyboardInterrupt:
        reason = "SIGINT"
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if reason == "duration_elapsed":
            reason = "error"
    finally:
        recorder.stop()
        ended_perf_ns, ended_unix_ns = time.perf_counter_ns(), time.time_ns()
        try:
            source.close()
        except Exception as exc:
            error = error or f"SDK close failed: {exc}"
        if writer.ident is not None:
            finish_writer(writer, recorder.packets)
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
        absent = [name for name in selected_names if not writer.body_rows.get(name)]
        if writer.error:
            error = error or f"CSV writer failed: {writer.error}"
        elif not writer.counts["frames"]:
            error = error or "No frames were recorded. " + STREAM_HINT
        elif absent:
            error = error or f"No pose rows were recorded for selected bodies: {absent}"
        warnings = bool(recorder.stats["queue_dropped_frames"] or recorder.stats["source_frame_gaps"]
                        or recorder.stats["frame_number_resets"] or any(writer.invalid_rows.values()))
        metadata.update({
            "status": "failed" if error else "completed_with_warnings" if warnings else "complete",
            "stop_reason": reason, "error": error, "ended_unix_ns": ended_unix_ns,
            "duration_s": (ended_perf_ns - started_perf_ns) / 1e9,
            "rows": writer.counts, "rigid_body_rows": writer.body_rows,
            "invalid_numeric_rows": writer.invalid_rows, **recorder.stats,
        })
        try:
            write_json(metadata_path, metadata)
        finally:
            lock_path.unlink(missing_ok=True)
    print(f"Status: {metadata['status']} | frames={writer.counts['frames']} | poses={writer.counts['rigid_bodies']}")
    print(f"Metadata: {metadata_path}")
    if error:
        print(f"[FAIL] {error}", file=sys.stderr)
        return 2
    if warnings:
        print("[WARN] Frame gaps, queue drops, frame resets or invalid numeric rows were recorded; inspect metadata.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return {"capture": run_capture, "list": run_list, "doctor": run_doctor}[args.command](args)
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 130
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2
