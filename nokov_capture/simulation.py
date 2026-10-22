"""Synthetic input for checking the complete capture pipeline without hardware."""

from __future__ import annotations

import math
import threading
import time
from types import SimpleNamespace as NS
from typing import Callable


class SimulatedSource:
    version: list[int] = []

    def __init__(self, names: list[str], rate: float):
        self.names = names or ["pico_hmd", "pico_tracker_left", "pico_tracker_right"]
        self.rate = rate
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def connect(self, callback: Callable) -> dict:
        self._callback = callback
        return {
            "rigid_bodies": {i + 1: name for i, name in enumerate(self.names)},
            "frame_rate_hz": self.rate,
        }

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="nokov-simulator", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        started = time.monotonic()
        index = 0
        while not self._stop.is_set():
            elapsed = index / self.rate
            bodies = []
            for body_id, _name in enumerate(self.names, 1):
                angle = elapsed + body_id * 0.2
                x, y, z = 100 * math.cos(angle), body_id * 300.0, 1000 + 100 * math.sin(angle)
                markers = [(x, y, z), (x + 30, y, z), (x, y + 30, z)]
                bodies.append(NS(
                    ID=body_id, x=x, y=y, z=z, qx=0.0, qy=0.0,
                    qz=math.sin(angle / 2), qw=math.cos(angle / 2),
                    nMarkers=3, Markers=markers,
                    MarkerIDs=[body_id * 10 + i for i in range(3)],
                    MarkerSizes=[10.0] * 3, MeanError=0.1, params=1,
                ))
            self._callback(NS(
                iFrame=index, iTimeStamp=int(elapsed * 1_000_000), fLatency=0.0,
                Timecode=0, TimecodeSubframe=0, nMarkerSets=0,
                nRigidBodies=len(bodies), RigidBodies=bodies,
                nSkeletons=0, nOtherMarkers=0,
            ))
            index += 1
            self._stop.wait(max(0.0, started + index / self.rate - time.monotonic()))

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
