"""Settings of the desktop app: named profiles, stored as JSON in %APPDATA%\\KatBridge\\config.json.

A profile only holds the options that differ from the command line defaults, keyed like the argparse
destinations of bridge.py (vmax, xr_hand, ...). Override the file location with KATBRIDGE_CONFIG.
"""

import json
import os

DEFAULT_PROFILE = "Default"
DEFAULT_WEIGHT = 75.0  # kg, for the energy estimate


def config_path():
    explicit = os.environ.get("KATBRIDGE_CONFIG")
    if explicit:
        return explicit
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "KatBridge", "config.json")


def empty():
    return {
        "profile": DEFAULT_PROFILE,
        "autostart": False,
        "weight": DEFAULT_WEIGHT,
        "distance_scale": 1.0,
        "profiles": {DEFAULT_PROFILE: {}},
    }


def positive(value, default):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < float("inf")
    return float(value) if ok else default


def load(path=None):
    """Never fails: a missing or broken file gives the defaults."""
    path = path or config_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return empty()
    if not isinstance(data, dict) or not isinstance(data.get("profiles"), dict) or not data["profiles"]:
        return empty()
    data["profiles"] = {k: v for k, v in data["profiles"].items() if isinstance(v, dict)} or empty()["profiles"]
    if data.get("profile") not in data["profiles"]:
        data["profile"] = next(iter(data["profiles"]))
    data["autostart"] = bool(data.get("autostart", False))
    data["weight"] = positive(data.get("weight"), DEFAULT_WEIGHT)
    data["distance_scale"] = positive(data.get("distance_scale"), 1.0)
    return data


def save(data, path=None):
    """Writes atomically (temporary file, then rename) so a crash never leaves half a file."""
    path = path or config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def args_from(parser, values):
    """argparse Namespace with the parser's defaults, overridden by the known keys of values."""
    args = parser.parse_args([])
    for k, v in values.items():
        if hasattr(args, k):
            setattr(args, k, v)
    return args


def changed_values(parser, args, keys):
    """The subset of keys whose value in args differs from the parser default (what a profile stores)."""
    defaults = parser.parse_args([])
    return {k: getattr(args, k) for k in keys if getattr(args, k) != getattr(defaults, k)}
