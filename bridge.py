"""Step 2: send KAT walking data to games as a virtual gamepad, vJoy joystick or OpenXR thumbstick.

python bridge.py --dry-run        # only show what would be sent
python bridge.py                  # real virtual gamepad (needs ViGEmBus + vgamepad)
pythonw gui.py                    # the same with a desktop app instead of command line options
"""

import argparse
import os
import sys
import time

try:
    import msvcrt  # Windows only: key R = recenter direction
except ImportError:
    msvcrt = None  # type: ignore[assignment]

from katbridge import config, stats
from katbridge.i18n import _
from katbridge.mapping import StickConfig
from katbridge.runner import SPRINT_BUTTONS, VR_STICK_DEFAULTS, Bridge, BridgeError  # noqa: F401 (re-exported)
from katbridge.turn import YawConfig

HERE = os.path.dirname(os.path.abspath(__file__))


def build_parser():
    ap = argparse.ArgumentParser(
        description=_("Send KAT walking data to games as a virtual gamepad, vJoy joystick or OpenXR thumbstick.")
    )
    ap.add_argument(
        "--dll",
        default=os.environ.get("KAT_SDK_DLL", os.path.join(HERE, "lib", "KATSDKWarpper.dll")),
        help=_("Path to KATSDKWarpper.dll"),
    )
    ap.add_argument("--serial", default="", help=_("Treadmill serial number; empty = first device"))
    ap.add_argument("--dry-run", action="store_true", help=_("Do not create a virtual device, only show the values"))
    ap.add_argument(
        "--backend",
        choices=["vigem", "vjoy", "openxr"],
        default="vigem",
        help=_(
            "vigem = virtual Xbox 360 pad (XInput), vjoy = DirectInput joystick, "
            "openxr = VR controller thumbstick via the OpenXR layer (openxr-layer/)"
        ),
    )
    ap.add_argument(
        "--xr-heading",
        choices=["body", "head"],
        default="body",
        help=_("openxr: body = walk where the body points, head = walk where you look"),
    )
    ap.add_argument(
        "--xr-stick",
        "--xr-hand",
        dest="xr_hand",
        choices=["left", "right"],
        default="left",
        help=_("openxr: stick that receives walking (most games, also with UEVR, move with the left stick)"),
    )
    ap.add_argument(
        "--xr-trim",
        type=float,
        default=20.0,
        help=_("openxr: seconds over which the body-to-head alignment is trimmed while walking (0 = off)"),
    )
    ap.add_argument(
        "--xr-yaw-sign",
        choices=["auto", "normal", "inverted"],
        default="normal",
        help=_("openxr: direction of KAT yaw (measured on a C2+E: normal); auto detects it from joint head/body turns"),
    )
    ap.add_argument(
        "--xr-deadband",
        type=float,
        default=6.0,
        help=_("openxr: degrees; smaller body-to-head angles (hip sway) barely steer, full effect at twice the value"),
    )
    ap.add_argument(
        "--xr-smooth", type=float, default=0.3, help=_("openxr: smoothing of the body-to-head angle in s (0 = off)")
    )
    ap.add_argument(
        "--xr-output",
        choices=["stick", "space"],
        default="stick",
        help=_(
            "openxr: stick = move the thumbstick, space = shift the play space (the game sees real "
            "walking, no controller input; games usually do not collide this movement)"
        ),
    )
    ap.add_argument(
        "--xr-speed",
        type=float,
        default=1.5,
        help=_("openxr space: walking speed in the game (m/s) at full deflection"),
    )
    ap.add_argument(
        "--xr-touch",
        choices=["on", "off"],
        default="on",
        help=_("openxr: also report 'thumb on stick' while walking, like real stick use"),
    )
    ap.add_argument(
        "--xr-gesture",
        choices=["on", "off"],
        default="off",
        help=_(
            "openxr: hold both thumbstick clicks for 1 s to turn walking off and on in VR (the "
            "controllers vibrate; turning on also recenters)"
        ),
    )
    ap.add_argument("--vjoy-id", type=int, default=1, help=_("vJoy device number"))
    ap.add_argument("--vjoy-dll", default=None, help=_("Path to vJoyInterface.dll (default: standard locations)"))
    ap.add_argument("--vjoy-sprint-button", type=int, default=1, help=_("vJoy button for sprint (0 = none)"))
    ap.add_argument(
        "--vjoy-invert-y", action="store_true", help=_("Invert Y (default like a real stick: forward = low axis value)")
    )
    ap.add_argument("--vjoy-invert-x", action="store_true", help=_("Invert X (sideways)"))
    ap.add_argument("--rate", type=float, default=100.0, help=_("Poll rate in Hz"))
    stick = StickConfig()
    # Defaults per backend: Star Citizen as before, VR (openxr) more direct, see VR_STICK_DEFAULTS
    ap.add_argument(
        "--vmax",
        type=float,
        default=None,
        help=_("Speed (m/s) for full stick deflection (default {d}, openxr 3.0)").format(d=stick.vmax),
    )
    ap.add_argument(
        "--deadzone",
        type=float,
        default=None,
        help=_("Dead zone in m/s (default {d}, openxr 0.2)").format(d=stick.deadzone),
    )
    ap.add_argument(
        "--expo",
        type=float,
        default=None,
        help=_("Curve, 1 = linear, <1 = more deflection when walking slowly (default {d}, openxr 0.6)").format(
            d=stick.expo
        ),
    )
    ap.add_argument(
        "--smooth",
        type=float,
        default=None,
        help=_(
            "Smoothing time constant in s, 0 = off (default 0.25, openxr 0.12). The KAT signal is "
            "stair-shaped; smaller = more direct, larger = calmer"
        ),
    )
    ap.add_argument(
        "--strafe-gain", type=float, default=stick.lateral_gain, help=_("Gain for sideways movement (0 = off)")
    )
    ap.add_argument(
        "--strafe-ratio",
        type=float,
        default=stick.lateral_ratio,
        help=_("Sideways values only count if |x| >= ratio*|z| (suppresses spikes while walking; 0 = off)"),
    )
    ap.add_argument(
        "--strafe-deadzone",
        type=float,
        default=stick.lateral_deadzone,
        help=_("Sideways values below this (m/s) are ignored"),
    )
    ap.add_argument(
        "--sprint", choices=sorted(SPRINT_BUTTONS), default="left_thumb", help=_("Button held while walking fast")
    )
    ap.add_argument(
        "--sprint-on", type=float, default=stick.sprint_on, help=_("Sprint starts above this stick deflection")
    )
    ap.add_argument(
        "--sprint-off", type=float, default=stick.sprint_off, help=_("Sprint ends below this stick deflection")
    )
    yaw_defaults = YawConfig()
    ap.add_argument(
        "--heading",
        choices=["on", "off"],
        default="off",
        help=_(
            "Rotate the walk direction by the body angle (for games where the headset is only a "
            "camera). Press R in the console to recenter (now = forward)"
        ),
    )
    ap.add_argument("--heading-invert", action="store_true", help=_("Invert the direction of --heading"))
    ap.add_argument(
        "--yaw",
        choices=["rate", "offset", "off"],
        default=yaw_defaults.mode,
        help=_(
            "Body turn -> rotation axis (vJoy: Rx, ViGEm: right stick X). rate = turn speed, "
            "offset = deviation from the start direction, off = disabled"
        ),
    )
    ap.add_argument("--yaw-gain", type=float, default=yaw_defaults.gain, help=_("Gain for the rotation axis"))
    ap.add_argument(
        "--yaw-rate-max", type=float, default=yaw_defaults.rate_max, help=_("Degrees/s for full deflection (rate)")
    )
    ap.add_argument(
        "--yaw-deadzone",
        type=float,
        default=yaw_defaults.rate_deadzone,
        help=_("Degrees/s below which there is no rotation (rate)"),
    )
    ap.add_argument("--yaw-invert", action="store_true", help=_("Invert the rotation direction"))
    ap.add_argument(
        "--stop-mode",
        choices=["auto", "motion", "feet", "off"],
        default="auto",
        help=_("Standing detection: motion = motionType static, feet = both feet still, auto = either"),
    )
    ap.add_argument("--stop-hold", type=float, default=0.12, help=_("Seconds of standing before movement goes to 0"))
    ap.add_argument(
        "--release", type=float, default=stick.release_tau, help=_("Time constant (s) when releasing / standing")
    )
    ap.add_argument(
        "--show-sdk-messages", action="store_true", help=_("Do not hide the KAT DLL's console messages at startup")
    )
    ap.add_argument("--log", default=None, help=_("CSV log (time, KAT values, standing, output) for troubleshooting"))
    ap.add_argument(
        "--stats-name",
        default=config.DEFAULT_PROFILE,
        help=_("Name under which the walking statistics are stored, for example the game"),
    )
    ap.add_argument("--no-stats", action="store_true", help=_("Do not store walking statistics"))
    ap.add_argument(
        "--weight",
        type=float,
        default=None,
        help=_("Body weight in kg for the energy estimate (default: the desktop app's setting)"),
    )
    ap.add_argument(
        "--distance-scale",
        type=float,
        default=None,
        help=_("Correction factor for the distance (default: the desktop app's setting)"),
    )
    ap.add_argument("--show-stats", action="store_true", help=_("Show the stored walking statistics and quit"))
    return ap


def new_session(args):
    """The statistics of this run; a dry run counts, but stores nothing."""
    saved = config.load()
    return stats.Session(
        args.stats_name,
        weight=config.positive(args.weight, saved["weight"]),
        scale=config.positive(args.distance_scale, saved["distance_scale"]),
        path=None if args.no_stats or args.dry_run else stats.sessions_path(),
    )


def summary(counters):
    return _("{steps} steps, {distance}, {time} walking, about {kcal:.0f} kcal").format(
        steps=counters["steps"],
        distance=stats.fmt_distance(counters["distance_m"]),
        time=stats.fmt_time(counters["walk_s"]),
        kcal=counters["kcal"],
    )


def show_stats():
    totals = stats.totals(stats.load())
    if not totals:
        print(_("No walking statistics stored yet."))
    for name, t in totals.items():
        print(_("{name} ({n} sessions): {summary}").format(name=name, n=t["sessions"], summary=summary(t)))


def main():
    args = build_parser().parse_args()
    if args.show_stats:
        show_stats()
        return
    session = new_session(args)
    try:
        bridge = Bridge(args, session=session)
        bridge.open()
    except (BridgeError, ValueError) as e:
        sys.exit(_("ERROR: {e}").format(e=e))

    print(_("Bridge running. Ctrl+C quits. Waiting for treadmill ..."))
    yes, no = _("yes"), _("no")
    width = max(len(yes), len(no))
    last_print = 0.0

    def show(st):
        nonlocal last_print
        if msvcrt and msvcrt.kbhit() and msvcrt.getwch().lower() == "r" and st.connected:
            bridge.recenter()
            print("\n" + _("Direction recentered (yaw {yaw:+.1f}).").format(yaw=st.yaw))
        now = time.perf_counter()
        if args.dry_run and now - last_print > 0.2:
            last_print = now
            print(
                f"\rKAT x={st.vx:+5.2f} z={st.vz:+5.2f} m/s -> stick x={st.x:+.2f} y={st.y:+.2f} "
                f"turn={st.turn:+.2f} yaw={st.yaw:+6.1f} rel={st.rel:+6.1f} "
                f"stop={(yes if st.stop else no):<{width}} sprint={(yes if st.sprint else no):<{width}}   ",
                end="",
                flush=True,
            )

    try:
        bridge.run(lambda: False, show)
    except KeyboardInterrupt:
        print("\n" + _("Quitting ..."))
    finally:
        bridge.close()
        print(_("This session: {summary}").format(summary=summary(session.record())))


if __name__ == "__main__":
    main()
