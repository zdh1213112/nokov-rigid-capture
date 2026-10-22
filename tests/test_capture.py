from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import csv
import ctypes as C
import io
import json
import math
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from nokov_capture import cli
from nokov_capture.recorder import (
    CsvWriter, Recorder, claim_output, finish_writer, snapshot_frame, valid_pose,
)
from nokov_capture.sdk import decode_name, initialize_client


ROOT = Path(__file__).resolve().parents[1]


class NativeBody(C.Structure):
    _fields_ = [
        ("ID", C.c_int), *[(key, C.c_float) for key in ("x", "y", "z", "qx", "qy", "qz", "qw")],
        ("nMarkers", C.c_int), ("Markers", C.POINTER(C.c_float * 3)),
        ("MarkerIDs", C.POINTER(C.c_int)), ("MarkerSizes", C.POINTER(C.c_float)),
        ("MeanError", C.c_float), ("params", C.c_short),
    ]


def make_frame(number=1):
    points = ((C.c_float * 3) * 1)((1, 2, 3))
    ids, sizes = (C.c_int * 1)(42), (C.c_float * 1)(10)
    body = NativeBody(7, 100, 200, 300, 0, 0, 0, 1, 1, points, ids, sizes, 0.1, 1)
    return NS(
        iFrame=number, iTimeStamp=1234567890123456789, fLatency=0.001,
        Timecode=0, TimecodeSubframe=0, nMarkerSets=0,
        nRigidBodies=1, RigidBodies=[body], nSkeletons=0, nOtherMarkers=0,
    )


class CoreTests(unittest.TestCase):
    def test_callback_registered_before_initialize_and_group_override(self):
        calls = []
        client = NS(
            PySetDataCallback=lambda *args: calls.append(("callback", args)) or 0,
            PySetMulticastAddress=lambda *args: calls.append(("multicast", args)) or 0,
            Initialize=lambda *args: calls.append(("initialize", args)) or 0,
        )
        initialize_client(client, "10.1.1.198", lambda *_: None, "239.239.239.52")
        self.assertEqual([name for name, _args in calls], ["callback", "multicast", "initialize"])
        self.assertEqual(calls[-1][1], (b"10.1.1.198",))

    def test_registration_failure_does_not_initialize(self):
        client = NS(PySetDataCallback=lambda *_: 5, Initialize=lambda *_: self.fail("must not initialize"))
        with self.assertRaisesRegex(RuntimeError, "PySetDataCallback"):
            initialize_client(client, "server", lambda *_: None)

    def test_snapshot_copies_native_buffers_and_preserves_units(self):
        frame = make_frame()
        packet = snapshot_frame(frame, {7: "刚体"}, {7})
        frame.RigidBodies[0].x = 999
        frame.RigidBodies[0].Markers[0][0] = 888
        frame.RigidBodies[0].MarkerIDs[0] = 111
        row = packet["rigid_bodies"][0]
        self.assertEqual((row["x_mm"], row["qx"], row["qw"]), (100, 0, 1))
        self.assertEqual(row["device_timestamp_raw"], 1234567890123456789)
        self.assertEqual(packet["rigid_markers"][0]["x_mm"], 1)
        self.assertEqual(packet["rigid_markers"][0]["marker_id"], 42)
        self.assertEqual(row["receive_unix_ns"], packet["frames"][0]["receive_unix_ns"])

    def test_filter_and_null_marker_buffers(self):
        frame = make_frame()
        packet = snapshot_frame(frame, {7: "head"}, {8})
        self.assertEqual(packet["rigid_bodies"], [])
        self.assertEqual(packet["frames"][0]["recorded_rigid_body_count"], 0)
        body = frame.RigidBodies[0]
        body.Markers = C.POINTER(C.c_float * 3)()
        self.assertEqual(snapshot_frame(frame, {7: "head"}, {7})["rigid_markers"], [])
        self.assertEqual(snapshot_frame(make_frame(), {7: "head"}, {7}, False)["rigid_markers"], [])

    def test_invalid_samples_preserved_and_flagged(self):
        self.assertTrue(valid_pose((0, 0, 0, 0, 0, 0, 1)))
        for values in (
            (9999999, 0, 0, 0, 0, 0, 1), (0, 0, 0, 0, 0, 0, 0),
            (math.nan, 0, 0, 0, 0, 0, 1), (0, 0, 0, math.inf, 0, 0, 1),
        ):
            self.assertFalse(valid_pose(values))
        frame = make_frame()
        frame.RigidBodies[0].x = 9999999
        row = snapshot_frame(frame, {7: "head"}, {7})["rigid_bodies"][0]
        self.assertEqual((row["x_mm"], row["valid_numeric"]), (9999999, 0))

    def test_duplicates_gaps_resets_queue_overflow_and_callback_errors(self):
        recorder = Recorder(1, False)
        recorder.names, recorder.selected = {7: "head"}, {7}
        recorder.accepting = True
        for number in (1, 1, 4, 0):
            recorder.on_frame(make_frame(number))
        self.assertEqual(recorder.stats["received_frames"], 3)
        self.assertEqual(recorder.stats["duplicate_frames"], 1)
        self.assertEqual(recorder.stats["source_frame_gaps"], 2)
        self.assertEqual(recorder.stats["frame_number_resets"], 1)
        self.assertEqual(recorder.stats["queue_dropped_frames"], 2)
        recorder.on_frame(NS())
        self.assertEqual(recorder.stats["callback_errors"], 1)
        recorder.stop()
        recorder.on_frame(make_frame(5))
        self.assertEqual(recorder.stats["received_frames"], 3)

    def test_utf8_and_gb18030_names(self):
        for encoding in ("utf-8", "gb18030"):
            self.assertEqual(decode_name("头部".encode(encoding) + b"\0junk"), "头部")

    def test_existing_outputs_and_concurrent_lock_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            lock = claim_output(output)
            with self.assertRaisesRegex(RuntimeError, "locked"):
                claim_output(output)
            lock.unlink()
            original = output / "nokov_rigid_bodies.csv"
            original.write_text("keep me", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "not empty"):
                claim_output(output)
            self.assertEqual(original.read_text(), "keep me")
            self.assertFalse(lock.exists())

    def test_writer_failure_with_full_queue_does_not_deadlock(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / "nokov_frames.csv").write_text("existing")
            packets = queue.Queue(maxsize=1)
            packets.put({})
            writer = CsvWriter(output, packets, 0.1)
            writer.start()
            self.assertTrue(writer.ready.wait(2))
            finish_writer(writer, packets)
            self.assertIsInstance(writer.error, FileExistsError)
            self.assertEqual((output / "nokov_frames.csv").read_text(), "existing")


class CaptureTests(unittest.TestCase):
    def capture(self, *arguments):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = cli.main(["capture", *map(str, arguments)])
        return result, output.getvalue()

    def test_end_to_end_csv_counts_filtering_and_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            result, log = self.capture("--simulate", "--output", directory,
                                       "--duration", 0.15, "--rigid-body", "头部",
                                       "--rigid-body", "left", "--rigid-body", "left")
            self.assertEqual(result, 0, log)
            output = Path(directory)
            metadata = json.loads((output / "capture_metadata.json").read_text())
            self.assertEqual(metadata["status"], "complete")
            self.assertTrue(metadata["simulated"])
            self.assertEqual(metadata["selected_rigid_bodies"], ["头部", "left"])
            for key, filename in metadata["files"].items():
                with (output / filename).open(encoding="utf-8-sig", newline="") as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), metadata["rows"][key])
            self.assertGreater(metadata["rows"]["frames"], 0)
            self.assertEqual(metadata["rows"]["rigid_bodies"], 2 * metadata["rows"]["frames"])
            self.assertFalse((output / ".capture.lock").exists())
            before = (output / "nokov_rigid_bodies.csv").read_bytes()
            result, _ = self.capture("--simulate", "--output", directory, "--duration", 0.1)
            self.assertEqual(result, 2)
            self.assertEqual((output / "nokov_rigid_bodies.csv").read_bytes(), before)

    def test_original_command_shape_and_no_markers(self):
        with tempfile.TemporaryDirectory() as directory:
            result, log = self.capture("--simulate", "--session", "session_test",
                                       "--output-root", directory, "--mode", "multi-rigid",
                                       "--duration", 0.1, "--no-markers", "--rigid-body", "pico_hmd")
            self.assertEqual(result, 0, log)
            metadata = json.loads((Path(directory) / "session_test/nokov/capture_metadata.json").read_text())
            self.assertEqual(metadata["rows"]["rigid_markers"], 0)

    def test_empty_and_stalled_stream_fail_and_finalize_metadata(self):
        class NoFrames:
            version = [3, 0, 1]

            def connect(self, callback):
                return {"rigid_bodies": {7: "head"}, "frame_rate_hz": 100}

            def start(self):
                pass

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory, patch.object(cli, "make_source", return_value=NoFrames()):
            result, log = self.capture("--output", directory, "--stream-timeout", 0.1)
            self.assertEqual(result, 2, log)
            metadata = json.loads((Path(directory) / "capture_metadata.json").read_text())
            self.assertEqual(metadata["status"], "failed")
            self.assertEqual(metadata["stop_reason"], "stream_timeout")
            self.assertEqual(metadata["rows"]["frames"], 0)
            self.assertFalse((Path(directory) / ".capture.lock").exists())

    def test_missing_asset_does_not_create_output(self):
        class Source:
            def connect(self, callback):
                return {"rigid_bodies": {7: "head"}, "frame_rate_hz": 100}

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory, patch.object(cli, "make_source", return_value=Source()):
            destination = Path(directory) / "new"
            result, _ = self.capture("--output", destination, "--rigid-body", "typo")
            self.assertEqual(result, 2)
            self.assertFalse(destination.exists())

    def test_csv_write_error_finalizes_failure_metadata(self):
        original_open = Path.open

        def fail_csv(path, *args, **kwargs):
            if path.suffix == ".csv":
                raise OSError("simulated disk full")
            return original_open(path, *args, **kwargs)

        with tempfile.TemporaryDirectory() as directory, patch.object(Path, "open", fail_csv):
            result, log = self.capture("--simulate", "--output", directory, "--duration", 0.1)
            self.assertEqual(result, 2, log)
            metadata = json.loads((Path(directory) / "capture_metadata.json").read_text())
            self.assertEqual(metadata["status"], "failed")
            self.assertIn("disk full", metadata["error"])

    def test_invalid_durations_and_session_paths(self):
        for value in ("-1", "nan", "inf"):
            with self.subTest(value=value), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.build_parser().parse_args(["capture", "--duration", value])
        for session in ("..", "../outside", "/tmp/outside"):
            result, _ = self.capture("--simulate", "--session", session)
            self.assertEqual(result, 2)

    def test_list_and_doctor_without_sdk(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["list", "--simulate"]), 0)
            self.assertEqual(cli.main(["doctor", "--simulate"]), 0)
            self.assertEqual(cli.main(["doctor", "--simulate", "--skip-live"]), 0)

    @unittest.skipIf(os.name == "nt", "POSIX SIGTERM test")
    def test_sigterm_flushes_files_and_records_stop_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            process = subprocess.Popen(
                [sys.executable, str(ROOT / "capture.py"), "capture", "--simulate", "--output", directory],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        self.fail(str(process.communicate()))
                    if (Path(directory) / "nokov_frames.csv").exists():
                        break
                    time.sleep(0.02)
                else:
                    self.fail("capture did not start")
                time.sleep(0.1)
                process.send_signal(signal.SIGTERM)
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, stdout + stderr)
                metadata = json.loads((Path(directory) / "capture_metadata.json").read_text())
                self.assertEqual(metadata["stop_reason"], "SIGTERM")
                self.assertEqual(metadata["status"], "complete")
                self.assertGreater(metadata["rows"]["rigid_bodies"], 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()


if __name__ == "__main__":
    unittest.main()
