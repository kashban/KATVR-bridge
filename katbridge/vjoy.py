"""Output via vJoy (DirectInput joystick) using ctypes on vJoyInterface.dll.

Function signatures are taken from vJoyInterface.h (vJoy 2.1.x). tools/vjoy_test.py checks the device
without the treadmill.
"""

import ctypes
import os
import sys
from ctypes import POINTER, c_int, c_long, c_ubyte, c_uint
from typing import Optional

from katbridge.i18n import _

HID_USAGE_X = 0x30
HID_USAGE_Y = 0x31
HID_USAGE_RX = 0x33

VJD_STAT_OWN, VJD_STAT_FREE, VJD_STAT_BUSY, VJD_STAT_MISS, VJD_STAT_UNKN = range(5)

DLL_CANDIDATES = [
    r"C:\Program Files\vJoy\x64\vJoyInterface.dll",
    r"C:\Program Files\vJoy\vJoyInterface.dll",
    r"C:\Program Files (x86)\vJoy\x64\vJoyInterface.dll",
]


class VJoyError(RuntimeError):
    pass


def axis_value(v: float, axis_max: int = 32767, invert: bool = False) -> int:
    """Stick value -1..1 -> vJoy axis value 0..axis_max (0 = minimum, center at axis_max/2)."""
    v = -1.0 if v < -1.0 else 1.0 if v > 1.0 else v  # noqa: FURB136 (min/max turn NaN into -1)
    if invert:
        v = -v
    return round((v + 1.0) / 2.0 * axis_max)


def find_dll(explicit: Optional[str] = None) -> str:
    for p in [explicit, os.environ.get("VJOY_DLL"), *DLL_CANDIDATES]:
        if p and os.path.isfile(p):
            return p
    raise VJoyError(_("vJoyInterface.dll not found. Install vJoy or pass --vjoy-dll / VJOY_DLL."))


class VJoyDevice:
    def __init__(self, device_id: int = 1, dll_path: Optional[str] = None, turn_axis: bool = False):
        if sys.platform != "win32":
            raise VJoyError(_("vJoy only runs on Windows."))
        path = find_dll(dll_path)
        os.add_dll_directory(os.path.dirname(path))
        try:
            d = self._d = ctypes.CDLL(path)
        except OSError as e:
            raise VJoyError(_("Cannot load vJoyInterface.dll: {e}").format(e=e)) from e

        d.vJoyEnabled.restype = c_int
        d.GetVJDStatus.restype = c_int
        d.GetVJDStatus.argtypes = [c_uint]
        d.AcquireVJD.restype = c_int
        d.AcquireVJD.argtypes = [c_uint]
        d.RelinquishVJD.restype = None
        d.RelinquishVJD.argtypes = [c_uint]
        d.SetAxis.restype = c_int
        d.SetAxis.argtypes = [c_long, c_uint, c_uint]
        d.SetBtn.restype = c_int
        d.SetBtn.argtypes = [c_int, c_uint, c_ubyte]
        d.ResetVJD.restype = c_int
        d.ResetVJD.argtypes = [c_uint]
        d.GetVJDAxisExist.restype = c_int
        d.GetVJDAxisExist.argtypes = [c_uint, c_uint]
        d.GetVJDAxisMax.restype = c_int
        d.GetVJDAxisMax.argtypes = [c_uint, c_uint, POINTER(c_long)]
        d.GetVJDButtonNumber.restype = c_int
        d.GetVJDButtonNumber.argtypes = [c_uint]

        self.id = device_id
        if not d.vJoyEnabled():
            raise VJoyError(_("vJoy driver is not enabled (Configure vJoy / vJoy installation)."))
        status = d.GetVJDStatus(device_id)
        if status not in (VJD_STAT_FREE, VJD_STAT_OWN):
            hint = {
                VJD_STAT_BUSY: _("in use by another program"),
                VJD_STAT_MISS: _("not configured (Configure vJoy)"),
            }.get(status, _("unknown"))
            raise VJoyError(
                _("vJoy device {id} is not available (status {status}): {hint}").format(
                    id=device_id, status=status, hint=hint
                )
            )
        if not d.AcquireVJD(device_id):
            raise VJoyError(_("Cannot acquire vJoy device {id}.").format(id=device_id))
        self.turn_axis = turn_axis
        axes = [("X", HID_USAGE_X), ("Y", HID_USAGE_Y)] + ([("Rx", HID_USAGE_RX)] if turn_axis else [])
        for name, usage in axes:
            if not d.GetVJDAxisExist(device_id, usage):
                d.RelinquishVJD(device_id)
                raise VJoyError(
                    _("vJoy device {id} has no axis {axis}. Enable it in Configure vJoy.").format(
                        id=device_id, axis=name
                    )
                )
        mx = c_long(0)
        self.axis_max = (
            int(mx.value) if d.GetVJDAxisMax(device_id, HID_USAGE_X, ctypes.byref(mx)) and mx.value > 0 else 32767
        )
        self.buttons = int(d.GetVJDButtonNumber(device_id))
        self.reset()

    def set_axes(self, x: float, y: float, invert_y: bool = False, invert_x: bool = False):
        """x, y in -1..1; y positive = stick forward. Default like a real stick: forward = low value."""
        self._d.SetAxis(axis_value(x, self.axis_max, invert=invert_x), self.id, HID_USAGE_X)
        self._d.SetAxis(axis_value(y, self.axis_max, invert=not invert_y), self.id, HID_USAGE_Y)

    def set_turn(self, t: float):
        """Rotation axis (Rx), t in -1..1, positive = right."""
        if self.turn_axis:
            self._d.SetAxis(axis_value(t, self.axis_max), self.id, HID_USAGE_RX)

    def set_button(self, number: int, pressed: bool):
        self._d.SetBtn(1 if pressed else 0, self.id, number)

    def reset(self):
        self._d.ResetVJD(self.id)
        self.set_axes(0.0, 0.0)
        self.set_turn(0.0)

    def close(self):
        try:
            self.reset()
        finally:
            self._d.RelinquishVJD(self.id)
