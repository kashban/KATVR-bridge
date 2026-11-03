"""Output to the OpenXR layer (openxr-layer/) via shared memory.

The layer runs inside the game process and adds the vector to the game's thumbstick action.
The layout must match openxr-layer/src/kat_shm.h.
"""

import mmap
import struct
import sys
import time

from katbridge.i18n import _

SHM_NAME = "Local\\KatBridgeXR"
MAGIC = 0x5854414B  # 'KATX'
VERSION = 5
# magic, version, seq, connected, tick_ms, x, y, kat_yaw, trim_tau, heading_mode, hand, recenter, yaw_sign,
# debug, rel_deadband, rel_tau, flags, output_mode, move_speed
LAYOUT = struct.Struct("<IIIIQffffIIIiIffIIf")
OUTPUT = {"stick": 0, "space": 1}
FLAG_TOUCH = 1  # also report thumbstick/touch while walking
FLAG_GESTURE = 2  # in VR, holding both thumbstick clicks for 1 s turns walking off/on
WRITER_MUTEX = "Local\\KatBridgeXR.writer"
ERROR_ALREADY_EXISTS = 183
SEQ_OFFSET = 8

HEADING = {"head": 0, "body": 1}
HAND = {"left": 0, "right": 1}
YAW_SIGN = {"auto": 0, "normal": 1, "inverted": -1}


class XrLayerError(RuntimeError):
    pass


def tick_ms() -> int:
    """Same clock as GetTickCount64() in the layer (stale data detection)."""
    if sys.platform == "win32":
        import ctypes

        f = ctypes.windll.kernel32.GetTickCount64
        f.restype = ctypes.c_uint64
        return int(f())
    return int(time.monotonic() * 1000)


def pack_state(
    seq,
    connected,
    tick,
    x,
    y,
    kat_yaw,
    trim_tau,
    heading,
    hand,
    recenter,
    yaw_sign,
    debug=False,
    rel_deadband=0.0,
    rel_tau=0.0,
    flags=0,
    output=0,
    speed=0.0,
) -> bytes:
    return LAYOUT.pack(
        MAGIC,
        VERSION,
        seq,
        int(bool(connected)),
        tick,
        x,
        y,
        kat_yaw,
        trim_tau,
        heading,
        hand,
        recenter,
        yaw_sign,
        int(bool(debug)),
        rel_deadband,
        rel_tau,
        flags,
        output,
        speed,
    )


def acquire_writer_lock():
    """Only one bridge may write the shared memory (two writers break the seqlock).
    Returns the mutex handle; it stays open until the process exits."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    ctypes.set_last_error(0)
    h = k32.CreateMutexW(None, False, WRITER_MUTEX)
    if not h:
        raise XrLayerError(_("Cannot create mutex (error {code}).").format(code=ctypes.get_last_error()))
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        k32.CloseHandle(h)
        raise XrLayerError(_("A bridge with --backend openxr is already running. Quit it first."))
    return h


class XrLayerPad:
    """Like the other pads (set/update/close), plus set_body(), recenter() and configure()."""

    def __init__(
        self,
        heading="body",
        hand="right",
        trim=20.0,
        yaw_sign="normal",
        debug=False,
        deadband=6.0,
        smooth=0.3,
        touch=True,
        output="stick",
        speed=1.5,
        gesture=True,
    ):
        if sys.platform != "win32":
            raise XrLayerError(_("The OpenXR layer is only available on Windows."))
        self.configure(heading, hand, trim, yaw_sign, debug, deadband, smooth, touch, output, speed, gesture)
        self._lock = acquire_writer_lock()
        self._mm = mmap.mmap(-1, LAYOUT.size, tagname=SHM_NAME)
        self._seq = 0
        self._recenter = 0
        self.last_tick = 0
        self.x = self.y = self.yaw = 0.0
        self.connected = False

    def configure(
        self,
        heading="body",
        hand="right",
        trim=20.0,
        yaw_sign="normal",
        debug=False,
        deadband=6.0,
        smooth=0.3,
        touch=True,
        output="stick",
        speed=1.5,
        gesture=True,
    ):
        """Settings for the layer; they take effect with the next update(), also while a game runs."""
        self._deadband = float(deadband)
        self._smooth = float(smooth)
        self._flags = (FLAG_TOUCH if touch else 0) | (FLAG_GESTURE if gesture else 0)
        self._output = OUTPUT[output]
        self._speed = float(speed)
        self._heading = HEADING[heading]
        self._hand = HAND[hand]
        self._trim = float(trim)
        self._sign = YAW_SIGN[yaw_sign]
        self._debug = debug

    def set(self, x, y, sprint, turn=0.0):
        self.x, self.y = x, y  # no sprint or rotation axis in the layer; the head turns the view

    def set_body(self, yaw, connected):
        self.yaw, self.connected = yaw, connected

    def recenter(self):
        self._recenter = (self._recenter + 1) & 0xFFFFFFFF

    def update(self):
        # seqlock: odd sequence while writing, even afterwards
        self._seq = (self._seq + 1) & 0xFFFFFFFF
        self.last_tick = tick_ms()
        self._mm[: LAYOUT.size] = pack_state(
            self._seq,
            self.connected,
            self.last_tick,
            self.x,
            self.y,
            self.yaw,
            self._trim,
            self._heading,
            self._hand,
            self._recenter,
            self._sign,
            self._debug,
            self._deadband,
            self._smooth,
            self._flags,
            self._output,
            self._speed,
        )
        self._seq = (self._seq + 1) & 0xFFFFFFFF
        struct.pack_into("<I", self._mm, SEQ_OFFSET, self._seq)

    def close(self):
        self.x = self.y = 0.0
        self.connected = False
        self.update()
        self._mm.close()
        import ctypes

        ctypes.windll.kernel32.CloseHandle(self._lock)
