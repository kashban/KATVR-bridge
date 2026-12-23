"""ctypes wrapper for KATSDKWarpper.dll (KAT Universal SDK 1.9.2).

Struct layouts come from the SDK's KATNativeSDK.cs (Pack = 1). The total size
of TreadMillData (250 bytes) was cross-checked by disassembling GetWalkStatus:
the DLL copies exactly 0xFA bytes.

The DLL only works while KAT Gateway (or KAT Industry) is running: it reads
the master process path from shared memory and loads KATNativeSDK.dll from
there.
"""

import contextlib
import ctypes
import math
import os
import sys
from ctypes import Structure, c_char, c_char_p, c_double, c_float, c_int16, c_int32, c_uint8, c_uint32, c_void_p
from dataclasses import dataclass
from typing import Optional

from katbridge.i18n import _


class DeviceData(Structure):
    _pack_ = 1
    _fields_ = [
        ("btnPressed", c_uint8),
        ("isBatteryCharging", c_uint8),
        ("batteryLevel", c_float),
        ("firmwareVersion", c_uint8),
    ]


class TreadMillData(Structure):
    _pack_ = 1
    _fields_ = [
        ("deviceName", c_char * 64),
        ("connected", c_uint8),
        ("lastUpdateTimePoint", c_double),
        ("bodyRotationRaw", c_float * 4),  # Quaternion x, y, z, w (Unity)
        ("moveSpeed", c_float * 3),  # x, y, z in m/s, body-relative
        ("deviceDatas", DeviceData * 3),  # 0 = head/direction, 1 = left, 2 = right
        ("extraData", c_uint8 * 128),
    ]


class DeviceDescription(Structure):
    """Diagnostics only. Spare bytes at the end in case the layout differs."""

    _pack_ = 1
    _fields_ = [
        ("device", c_char * 63),
        ("isBusy", c_uint8),
        ("serialNumber", c_char * 64),
        ("pid", c_int32),
        ("vid", c_int32),
        ("deviceType", c_int16),
        ("deviceSource", c_int16),
        ("hidUsage", c_int32),
        ("_reserve", c_uint8 * 64),
    ]


class C2ExtraInfo(Structure):
    """Interpretation of TreadMillData.extraData for KAT Walk C2."""

    _pack_ = 1
    _fields_ = [
        ("isLeftGround", c_uint8),
        ("isRightGround", c_uint8),
        ("isLeftStatic", c_uint8),
        ("isRightStatic", c_uint8),
        ("motionType", c_int32),
        ("skatingSpeed", c_float * 3),
        ("lFootSpeed", c_float * 3),
        ("rFootSpeed", c_float * 3),
    ]


MOTION_TYPES = {0: "static", 1: "skating", 2: "keep_skating", 3: "microaction", 4: "move"}

assert ctypes.sizeof(DeviceData) == 7
assert ctypes.sizeof(TreadMillData) == 250
assert ctypes.sizeof(C2ExtraInfo) == 44


def yaw_deg(q: tuple[float, float, float, float]) -> float:
    """Yaw (rotation about the Unity Y axis) in degrees from quaternion (x, y, z, w)."""
    x, y, z, w = q
    return math.degrees(math.atan2(2.0 * (w * y + x * z), 1.0 - 2.0 * (x * x + y * y)))


@dataclass
class WalkState:
    name: str
    connected: bool
    speed: tuple[float, float, float]
    rotation: tuple[float, float, float, float]
    yaw: float
    battery: tuple[float, float, float]
    calibration_button: bool
    extra: Optional[C2ExtraInfo]
    raw: bytes

    @property
    def motion(self) -> str:
        if self.extra is None:
            return "?"
        return MOTION_TYPES.get(self.extra.motionType, str(self.extra.motionType))


def parse_walk_data(d: TreadMillData) -> WalkState:
    name = d.deviceName.decode("ascii", "replace")
    extra = None
    if "Coord2" in name or "C2" in name:
        extra = C2ExtraInfo.from_buffer_copy(bytes(d.extraData)[: ctypes.sizeof(C2ExtraInfo)])
    rot = tuple(d.bodyRotationRaw)
    return WalkState(
        name=name,
        connected=bool(d.connected),
        speed=tuple(d.moveSpeed),
        rotation=rot,
        yaw=yaw_deg(rot),
        battery=tuple(dd.batteryLevel for dd in d.deviceDatas),
        calibration_button=bool(d.deviceDatas[0].btnPressed),
        extra=extra,
        raw=bytes(d),
    )


class KatSdkError(RuntimeError):
    pass


class KatSdk:
    def __init__(self, dll_path: str):
        if sys.platform != "win32":
            raise KatSdkError(_("The KAT SDK DLL only runs on Windows."))
        if ctypes.sizeof(c_void_p) != 8:
            raise KatSdkError(_("64-bit Python is required (the DLL is x64)."))
        dll_path = os.path.abspath(dll_path)
        if not os.path.isfile(dll_path):
            raise KatSdkError(
                _("DLL not found: {path}\nExtract it from the .unitypackage with tools/extract_dll.py.").format(
                    path=dll_path
                )
            )
        os.add_dll_directory(os.path.dirname(dll_path))
        try:
            self._dll = ctypes.CDLL(dll_path)
        except OSError as e:
            raise KatSdkError(
                _(
                    "Cannot load DLL: {e}\nThe Microsoft Visual C++ Redistributable 2015-2022 (x64) may be missing."
                ).format(e=e)
            ) from e

        d = self._dll
        d.DeviceCount.restype = ctypes.c_int
        d.DeviceCount.argtypes = []
        d.GetDevicesDesc.restype = DeviceDescription
        d.GetDevicesDesc.argtypes = [c_uint32]
        d.GetWalkStatus.restype = TreadMillData
        d.GetWalkStatus.argtypes = [c_char_p]
        d.GetLastCalibratedTimeEscaped.restype = c_double
        d.GetLastCalibratedTimeEscaped.argtypes = []
        d.ForceConnect.restype = None
        d.ForceConnect.argtypes = [c_char_p]
        d.UnloadSDKLibrary.restype = None
        d.UnloadSDKLibrary.argtypes = []

    def device_count(self) -> int:
        return int(self._dll.DeviceCount())

    def device_description(self, index: int) -> DeviceDescription:
        return self._dll.GetDevicesDesc(index)

    def walk_state(self, serial: str = "") -> WalkState:
        return parse_walk_data(self._dll.GetWalkStatus(serial.encode("ascii")))

    def seconds_since_calibration(self) -> float:
        return float(self._dll.GetLastCalibratedTimeEscaped())

    def force_connect(self, serial: str) -> None:
        self._dll.ForceConnect(serial.encode("ascii"))

    def unload(self) -> None:
        with contextlib.suppress(Exception):
            self._dll.UnloadSDKLibrary()
