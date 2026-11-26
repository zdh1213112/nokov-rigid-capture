"""Synthetic input for checking the complete capture pipeline without hardware."""

from __future__ import annotations

import math
import threading
import time
from types import SimpleNamespace as NS
from typing import Callable


class SimulatedSource:
    version: list[int] = []

    def __init__(self, names: list[str], rate: float, hand_names: list[str] | None = None,
                 include_rigids: bool = False):
        self.names = names or ([] if hand_names is not None and not include_rigids
                               else ["pico_hmd", "pico_tracker_left", "pico_tracker_right"])
        self.hand_names = hand_names or []
        self.rate = rate
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def connect(self, callback: Callable) -> dict:
        self._callback = callback
        return {
            "rigid_bodies": {i + 1: name for i, name in enumerate(self.names)},
            "marker_sets": {name: [f"marker_{i:02d}" for i in range(24)] for name in self.hand_names},
            "skeletons": {i: {"name": name, "segments": {j: f"segment_{j:02d}" for j in range(1, 27)},
                              "parent_ids": {j: max(0, j - 1) for j in range(1, 27)}}
                          for i, name in enumerate(self.hand_names)},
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
            marker_sets, skeletons = [], []
            for skeleton_id, name in enumerate(self.hand_names):
                x = 100 * math.sin(elapsed)
                marker_sets.append(NS(szName=name.encode("utf-8"), nMarkers=24,
                                      Markers=[(x + j * 10, 200.0, 1000.0) for j in range(24)]))
                segments = [NS(ID=j, x=x + j * 5, y=200.0, z=1000.0,
                               qx=0.0, qy=0.0, qz=0.0, qw=1.0, MeanError=0.1, params=1)
                            for j in range(1, 27)]
                skeletons.append(NS(skeletonID=skeleton_id, nRigidBodies=26, RigidBodyData=segments))
            self._callback(NS(
                iFrame=index, iTimeStamp=int(elapsed * 1_000_000), fLatency=0.0,
                Timecode=0, TimecodeSubframe=0, nMarkerSets=len(marker_sets), MocapData=marker_sets,
                nRigidBodies=len(bodies), RigidBodies=bodies,
                nSkeletons=len(skeletons), Skeletons=skeletons, nOtherMarkers=0,
            ))
            index += 1
            self._stop.wait(max(0.0, started + index / self.rate - time.monotonic()))

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
