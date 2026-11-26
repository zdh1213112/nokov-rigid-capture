"""Load the vendor SDK and copy asset descriptions out of native memory."""

from __future__ import annotations

import importlib
import os
from pathlib import Path
import platform
import struct
import sys
import tempfile
from typing import Any, Callable
import zipfile


DEFAULT_WHEEL = (
    Path(__file__).resolve().parent.parent / "vendor" / "nokov_python_sdk"
    / "nokovpy-3.0.1-py3-none-any.whl"
)
_runtimes: list[tempfile.TemporaryDirectory] = []


def decode_name(value: Any) -> str:
    if isinstance(value, str):
        return value.split("\0", 1)[0]
    raw = bytes(value).split(b"\0", 1)[0]
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace")


def _import_sdk() -> Any:
    # nokovpy 3.0.1 changes cwd during import, even when CDLL loading fails.
    previous = Path.cwd()
    try:
        return importlib.import_module("nokov.nokovsdk")
    finally:
        os.chdir(previous)


def load_sdk(wheel: Path | None = None) -> Any:
    if platform.system() not in ("Linux", "Windows"):
        raise RuntimeError("Real capture requires Linux or Windows; use --simulate on this OS.")
    if struct.calcsize("P") != 8:
        raise RuntimeError("The vendor SDK requires 64-bit Python.")
    explicit = wheel or os.environ.get("NOKOV_SDK_WHEEL")
    installed_error = None
    if explicit is None:
        try:
            return _import_sdk()
        except (ImportError, OSError) as exc:
            installed_error = exc
    wheel_path = Path(explicit) if explicit else DEFAULT_WHEEL
    wheel_path = wheel_path.expanduser().resolve()
    if not wheel_path.is_file():
        detail = f" Installed SDK error: {installed_error}." if installed_error else ""
        raise RuntimeError(
            f"NOKOV SDK wheel not found: {wheel_path}.{detail} "
            "Obtain the matching nokovpy wheel from NOKOV, then run "
            "python -m pip install /path/to/nokovpy-3.0.1-py3-none-any.whl "
            "or pass --sdk-wheel PATH. Demo capture needs no SDK (--simulate)."
        )
    runtime = tempfile.TemporaryDirectory(prefix="nokov-rigid-sdk-", ignore_cleanup_errors=True)
    try:
        with zipfile.ZipFile(wheel_path) as archive:
            for member in archive.infolist():
                if not member.filename.startswith("nokov/"):
                    continue
                destination = (Path(runtime.name) / member.filename).resolve()
                if not destination.is_relative_to(Path(runtime.name).resolve()):
                    raise RuntimeError("Invalid path inside SDK wheel")
                archive.extract(member, runtime.name)
        if not (Path(runtime.name) / "nokov" / "nokovsdk.py").is_file():
            raise RuntimeError("The wheel does not contain nokov/nokovsdk.py")
        for name in list(sys.modules):
            if name == "nokov" or name.startswith("nokov."):
                del sys.modules[name]
        sys.path.insert(0, runtime.name)
        _runtimes.append(runtime)  # Native libraries must remain available until process exit.
        return _import_sdk()
    except (ImportError, OSError, zipfile.BadZipFile) as exc:
        raise RuntimeError(
            f"Cannot load native SDK from {wheel_path}: {exc}. "
            "Check the SDK's OS/CPU architecture and native runtime dependencies; "
            "Windows may require Microsoft Visual C++ x64 Runtime."
        ) from exc


def initialize_client(client: Any, server: str, callback: Callable,
                      multicast_address: str | None = None) -> None:
    # Register before Initialize: registering afterwards can yield descriptions
    # but zero streaming frames with the delivered Linux SDK.
    result = client.PySetDataCallback(callback, None)
    if result != 0:
        raise RuntimeError(f"PySetDataCallback failed: {result}")
    if multicast_address:
        result = client.PySetMulticastAddress(multicast_address.encode("utf-8"))
        if result != 0:
            raise RuntimeError(f"PySetMulticastAddress failed: {result}")
    result = client.Initialize(server.encode("utf-8"))
    if result != 0:
        raise RuntimeError(f"Cannot connect to XINGYING at {server}: SDK code {result}")


def read_descriptions(client: Any, sdk: Any) -> dict:
    pointer = sdk.POINTER(sdk.DataDescriptions)()
    result = client.PyGetDataDescriptions(pointer)
    if result != 0 or not pointer:
        raise RuntimeError(f"Cannot read asset descriptions: SDK code {result}")
    bodies, marker_sets, skeletons = {}, {}, {}
    descriptor_counts = {}
    frame_rate = None
    for index in range(pointer.contents.nDataDescriptions):
        description = pointer.contents.arrDataDescriptions[index]
        kind = int(description.type)
        descriptor_counts[kind] = descriptor_counts.get(kind, 0) + 1
        if kind == sdk.DataDescriptors.Descriptor_MarkerSet.value:
            value = description.Data.MarkerSetDescription.contents
            marker_sets[decode_name(value.szName)] = [
                decode_name(value.szMarkerNames[i]) for i in range(value.nMarkers)
            ]
        elif kind == sdk.DataDescriptors.Descriptor_RigidBody.value:
            value = description.Data.RigidBodyDescription.contents
            bodies[int(value.ID)] = decode_name(value.szName)
        elif kind == sdk.DataDescriptors.Descriptor_Skeleton.value:
            value = description.Data.SkeletonDescription.contents
            skeletons[int(value.skeletonID)] = {
                "name": decode_name(value.szName),
                "segments": {int(value.RigidBodies[i].ID): decode_name(value.RigidBodies[i].szName)
                             for i in range(value.nRigidBodies)},
                "parent_ids": {int(value.RigidBodies[i].ID): int(value.RigidBodies[i].parentID)
                               for i in range(value.nRigidBodies)},
            }
        elif kind == sdk.DataDescriptors.Descriptor_Param.value:
            frame_rate = int(description.Data.DataParam.contents.nFrameRate)
    return {"rigid_bodies": bodies, "marker_sets": marker_sets, "skeletons": skeletons,
            "frame_rate_hz": frame_rate, "descriptor_counts": descriptor_counts}


class LiveSource:
    def __init__(self, server: str, wheel: Path | None = None,
                 multicast_address: str | None = None):
        self.server = server
        self.wheel = wheel
        self.multicast_address = multicast_address
        self.client = None
        self._callback = None
        self.version: list[int] = []

    def connect(self, callback: Callable) -> dict:
        sdk = load_sdk(self.wheel)
        self.client = sdk.PySDKClient()
        self.version = [int(value) for value in self.client.PyNokovVersion()]

        def receive(pointer: Any, _user_data: Any) -> None:
            if pointer:
                callback(pointer.contents)

        self._callback = receive  # Keep the Python callback alive with the client.
        initialize_client(self.client, self.server, receive, self.multicast_address)
        return read_descriptions(self.client, sdk)

    def start(self) -> None:
        pass  # Initialize already started the native receiver.

    def close(self) -> None:
        # nokovpy 3.0.1 has no public close(). Its destructor performs
        # Uninitialize + DestroyClient. Drop our reference while callback lives.
        client, self.client = self.client, None
        del client
        self._callback = None
