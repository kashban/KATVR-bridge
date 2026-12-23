"""Treadmill body yaw -> rotation axis, and standing detection (pure computation)."""

import math
from dataclasses import dataclass
from typing import Optional


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v  # noqa: FURB136 (min/max turn NaN into lo)


def wrap_deg(d: float) -> float:
    """Wrap an angle difference to -180..180."""
    return (d + 180.0) % 360.0 - 180.0


@dataclass
class YawConfig:
    mode: str = "rate"  # rate = body turn speed -> axis; offset = deviation from the reference
    rate_max: float = 180.0  # deg/s for full axis deflection (rate)
    rate_deadzone: float = 4.0  # deg/s, below this no rotation (sensor noise, rocking)
    offset_range: float = 60.0  # degrees of deviation for full deflection (offset)
    offset_deadzone: float = 8.0
    gain: float = 1.0
    invert: bool = False
    smooth_tau: float = 0.05  # s


class YawMapper:
    """rate:   If the body turns at v deg/s, the axis deflects by v*gain/rate_max.
            With a matching in-game sensitivity the character follows the body (tune gain/rate_max).
    offset: Axis ~ deviation of the body from the reference direction (at start / after recenter()).
            While the body stays turned, the character keeps turning."""

    def __init__(self, cfg: YawConfig):
        self.cfg = cfg
        self.reset()

    def reset(self):
        self._prev: Optional[float] = None
        self._ref: Optional[float] = None
        self._rate = 0.0
        self._out = 0.0

    def recenter(self):
        self._ref = self._prev

    def update(self, yaw: float, dt: float) -> float:
        c = self.cfg
        if c.mode == "off":
            return 0.0
        if self._prev is None or self._ref is None:
            self._prev = yaw
            self._ref = yaw
            return 0.0
        delta = wrap_deg(yaw - self._prev)
        self._prev = yaw
        if c.mode == "offset":
            off = wrap_deg(yaw - self._ref)
            mag = abs(off)
            target = (
                0.0
                if mag < c.offset_deadzone
                else math.copysign(
                    clamp((mag - c.offset_deadzone) / (c.offset_range - c.offset_deadzone), 0.0, 1.0), off
                )
            )
        else:
            if dt <= 0:
                return self._out
            rate = delta / dt
            if c.smooth_tau > 0:
                self._rate += (rate - self._rate) * (1.0 - math.exp(-dt / c.smooth_tau))
                rate = self._rate
            mag = abs(rate)
            target = (
                0.0
                if mag < c.rate_deadzone
                else math.copysign(clamp((mag - c.rate_deadzone) / (c.rate_max - c.rate_deadzone), 0.0, 1.0), rate)
            )
        out = clamp(target * c.gain, -1.0, 1.0)
        self._out = -out if c.invert else out
        return self._out


def is_standing(motion_type: int, left_static: bool, right_static: bool, mode: str = "auto") -> bool:
    """Is the user standing? mode: motion (motionType == 0), feet (both feet still), auto (either), off."""
    if mode == "off":
        return False
    by_motion = motion_type == 0
    by_feet = bool(left_static) and bool(right_static)
    if mode == "motion":
        return by_motion
    if mode == "feet":
        return by_feet
    return by_motion or by_feet


class StopGate:
    """Debounces standing detection: 'stop' only after hold_s of uninterrupted standing."""

    def __init__(self, hold_s: float = 0.12):
        self.hold_s = hold_s
        self._t = 0.0

    def update(self, standing: bool, dt: float) -> bool:
        self._t = self._t + dt if standing else 0.0
        return self._t >= self.hold_s

    def reset(self):
        self._t = 0.0


class HeadingComp:
    """Rotates the stick vector by the body angle relative to the reference (character orientation).
    In Star Citizen the headset is only a camera; the character does not turn with it. Turning rel degrees
    to the right on the treadmill and walking 'forward' must move the character rotated by rel degrees."""

    def __init__(self, invert: bool = False):
        self.invert = invert
        self.ref: Optional[float] = None
        self.rel = 0.0

    def reset(self):
        self.ref = None
        self.rel = 0.0

    def recenter(self, yaw: float):
        self.ref = yaw
        self.rel = 0.0

    def apply(self, x: float, y: float, yaw: float):
        if self.ref is None:
            self.ref = yaw
        rel = wrap_deg(yaw - self.ref)
        self.rel = -rel if self.invert else rel
        a = math.radians(self.rel)
        c, s = math.cos(a), math.sin(a)
        return x * c + y * s, y * c - x * s
