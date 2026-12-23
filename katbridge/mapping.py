"""Maps KAT walking speed to gamepad stick and sprint (pure computation)."""

import math
from dataclasses import dataclass


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v  # noqa: FURB136 (min/max turn NaN into lo)


@dataclass
class StickConfig:
    # Defaults from the first probe log (C2+E): normal walking gives z ~ 1.5-3.5 m/s, peaks up to ~4.6;
    # the signal is stair-shaped (the value holds during a step).
    vmax: float = 4.0  # m/s for full stick deflection
    deadzone: float = 0.3  # m/s, below this stick = 0
    expo: float = 1.0  # 1 = linear, >1 = finer at low speed
    smooth_tau: float = 0.0  # s, smoothing time constant; 0 = off
    release_tau: float = 0.06  # s, faster release (stick shrinking / standing detected); 0 = same as smooth_tau
    sprint_on: float = 0.90  # stick magnitude at which sprint engages
    sprint_off: float = 0.75  # stick magnitude below which sprint ends
    # Sideways spikes (x up to +-1.9 m/s) occur at step changes, always together with high forward speed
    # (|x|/z <= 0.85 in the log). Real side-stepping has z ~ 0.
    lateral_deadzone: float = 0.4  # m/s, smaller sideways values are ignored
    lateral_ratio: float = 1.0  # x only counts if |x| >= ratio * |z| (0 = filter off)
    lateral_gain: float = (
        2.0  # gain for sideways speed above that (side-stepping is slower; 2.0 gives full deflection on a C2+E)
    )


class StickMapper:
    def __init__(self, cfg: StickConfig):
        self.set_config(cfg)
        self._x = 0.0
        self._y = 0.0
        self._sprint = False

    def set_config(self, cfg: StickConfig):
        """New settings; the current stick position is kept (live changes from the desktop app)."""
        if cfg.vmax <= cfg.deadzone:
            raise ValueError("vmax must be greater than deadzone")
        self.cfg = cfg

    def reset(self):
        self._x = self._y = 0.0
        self._sprint = False

    def update(self, vx: float, vz: float, dt: float, stop: bool = False):
        """vx = sideways, vz = forward (m/s, body-relative).
        Returns (stick_x, stick_y, sprint) with stick_* in -1..1, y positive = forward."""
        c = self.cfg
        if stop:
            vx = vz = 0.0
        if abs(vx) < c.lateral_deadzone or abs(vx) < c.lateral_ratio * abs(vz):
            vx = 0.0
        else:
            vx = math.copysign(abs(vx) - c.lateral_deadzone, vx) * c.lateral_gain
        mag = math.hypot(vx, vz)
        if mag == 0.0 or mag < c.deadzone:
            tx = ty = 0.0
            n = 0.0
        else:
            n = clamp((mag - c.deadzone) / (c.vmax - c.deadzone), 0.0, 1.0)
            n = n**c.expo
            tx = vx / mag * n
            ty = vz / mag * n

        if c.smooth_tau > 0 and dt > 0:
            self._x = self._follow(self._x, tx, dt, stop)
            self._y = self._follow(self._y, ty, dt, stop)
        else:
            self._x, self._y = tx, ty

        if self._sprint:
            if n < c.sprint_off:
                self._sprint = False
        elif n >= c.sprint_on:
            self._sprint = True

        return self._x, self._y, self._sprint

    def _follow(self, cur, target, dt, stop):
        c = self.cfg
        tau = c.smooth_tau
        if c.release_tau > 0 and (stop or abs(target) < abs(cur)):
            tau = min(tau, c.release_tau) if tau > 0 else c.release_tau
        return cur + (target - cur) * (1.0 - math.exp(-dt / tau))
