"""Walking statistics per game: steps, distance, walking time and an estimate of the energy used.

KAT Gateway only records SteamVR games. A Session counts while the bridge runs and is stored under a name (the
profile of the desktop app, or --stats-name) in %APPDATA%\\KatBridge\\sessions.jsonl, one JSON object per line.
A running session is written every SAVE_INTERVAL seconds, so closing the console window loses little; of several
lines with the same id the last one counts.
"""

import json
import math
import os
import time
import uuid
from datetime import datetime

from katbridge import config

SAVE_INTERVAL = 60.0  # s
MIN_SPEED = 0.1  # m/s, below this nobody walks (sensor noise)
MIN_AIR_TIME = 0.05  # s a foot must be up before its next contact is a step (contact flicker)
STEP_GRACE = 0.5  # s after the last movement in which a contact still belongs to walking
MAX_DT = 0.5  # s, a longer gap (PC asleep) is not walking time
RUN_SPEED = 2.2  # m/s, from here on the formula for running applies
COUNTERS = ("duration_s", "walk_s", "steps", "distance_m", "kcal")


def sessions_path():
    return os.path.join(os.path.dirname(config.config_path()), "sessions.jsonl")


def kcal_per_second(speed, weight):
    """ACSM metabolic equations on level ground: oxygen in ml/(kg min) from the speed; 1 l of oxygen = 5 kcal."""
    per_minute = speed * 60.0
    oxygen = 3.5 + (0.2 if speed >= RUN_SPEED else 0.1) * per_minute
    return oxygen * weight / 1000.0 * 5.0 / 60.0


class Session:
    """Counts one session. path=None: count only, do not store."""

    def __init__(self, name, weight=config.DEFAULT_WEIGHT, scale=1.0, path=None):
        self.name = name
        self.weight = weight
        self.scale = scale  # corrects the distance: the SDK's speed is not calibrated
        self.path = path
        self.id = uuid.uuid4().hex
        self.start = datetime.now().astimezone().isoformat(timespec="seconds")
        self.duration_s = self.walk_s = self.distance_m = self.kcal = 0.0
        self.steps = 0
        self._air = [0.0, 0.0]  # s without ground contact, left and right
        self._idle = math.inf  # s since the last movement
        self._saved_at = time.monotonic()

    def update(self, state, standing, dt):
        """Adds one poll of the treadmill (sdk.WalkState)."""
        dt = min(max(dt, 0.0), MAX_DT)
        self.duration_s += dt
        speed = math.hypot(state.speed[0], state.speed[2])
        if state.connected and speed > MIN_SPEED and not standing:
            speed *= self.scale
            self._idle = 0.0
            self.walk_s += dt
            self.distance_m += speed * dt
            self.kcal += kcal_per_second(speed, self.weight) * dt
        else:
            self._idle += dt
        if state.connected and state.extra is not None:
            for foot, ground in enumerate((state.extra.isLeftGround, state.extra.isRightGround)):
                if not ground:
                    self._air[foot] += dt
                    continue
                if self._air[foot] >= MIN_AIR_TIME and self._idle <= STEP_GRACE:
                    self.steps += 1
                self._air[foot] = 0.0

    def record(self):
        return {
            "id": self.id,
            "name": self.name,
            "start": self.start,
            "duration_s": round(self.duration_s, 1),
            "walk_s": round(self.walk_s, 1),
            "steps": self.steps,
            "distance_m": round(self.distance_m, 1),
            "kcal": round(self.kcal, 1),
        }

    def save_if_due(self):
        if time.monotonic() - self._saved_at >= SAVE_INTERVAL:
            self.save()

    def save(self):
        """Appends the current state; without a single step or metre there is nothing to store. Raises OSError."""
        self._saved_at = time.monotonic()
        if self.path is None or (self.steps == 0 and self.distance_m < 1.0):
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(self.record(), ensure_ascii=False) + "\n")


def _valid(r):
    return (
        isinstance(r, dict)
        and isinstance(r.get("id"), str)
        and isinstance(r.get("name"), str)
        and all(isinstance(r.get(k), (int, float)) for k in COUNTERS)
    )


def load(path=None):
    """All stored sessions in the order they began, skipping broken lines (a write cut off by a crash)."""
    found = {}
    try:
        with open(path or sessions_path(), encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if _valid(r):
                    found[r["id"]] = r
    except OSError:
        return []
    return list(found.values())


def totals(records):
    """{name: {"sessions": n, "steps": ..., ...}}, names sorted."""
    out: dict[str, dict] = {}
    for r in sorted(records, key=lambda r: r["name"].lower()):
        t = out.setdefault(r["name"], {"sessions": 0, **dict.fromkeys(COUNTERS, 0)})
        t["sessions"] += 1
        for k in COUNTERS:
            t[k] += r[k]
    return out


def fmt_time(seconds):
    minutes, sec = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02d}:{sec:02d}"


def fmt_distance(metres):
    return f"{metres / 1000:.2f} km" if metres >= 1000 else f"{metres:.0f} m"
