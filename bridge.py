"""Step 2: send KAT walking data to games as a virtual gamepad, vJoy joystick or OpenXR thumbstick.

    python bridge.py --dry-run        # only show what would be sent
    python bridge.py                  # real virtual gamepad (needs ViGEmBus + vgamepad)
"""
import argparse
import ctypes
import os
import sys
import time
try:
    import msvcrt  # Windows only: key R = recenter direction
except ImportError:
    msvcrt = None

from katbridge.i18n import _
from katbridge.mapping import StickConfig, StickMapper
from katbridge.sdk import KatSdk, KatSdkError
from katbridge.turn import HeadingComp, StopGate, YawConfig, YawMapper, is_standing

HERE = os.path.dirname(os.path.abspath(__file__))

SPRINT_BUTTONS = {
    "none": None,
    "left_thumb": "XUSB_GAMEPAD_LEFT_THUMB",
    "right_thumb": "XUSB_GAMEPAD_RIGHT_THUMB",
    "a": "XUSB_GAMEPAD_A",
    "b": "XUSB_GAMEPAD_B",
    "x": "XUSB_GAMEPAD_X",
    "y": "XUSB_GAMEPAD_Y",
    "left_shoulder": "XUSB_GAMEPAD_LEFT_SHOULDER",
    "right_shoulder": "XUSB_GAMEPAD_RIGHT_SHOULDER",
}


# VR games (--backend openxr): quicker start. Replayed from the Walkabout log: half deflection after
# 0.2-0.45 s instead of 1-1.5 s; normal walking is ~0.8, top speed is set in the game.
VR_STICK_DEFAULTS = dict(vmax=3.0, deadzone=0.2, expo=0.6, smooth=0.12)


class DryPad:
    """Placeholder without ViGEm: console output only."""
    def __init__(self):
        self.x = self.y = self.turn = 0.0
        self.sprint = False

    def set(self, x, y, sprint, turn=0.0):
        self.x, self.y, self.sprint, self.turn = x, y, sprint, turn

    def update(self):
        pass

    def close(self):
        pass


class ViGEmPad:
    def __init__(self, sprint_button):
        import vgamepad as vg  # imported here so --dry-run works without it installed
        self._vg = vg
        self._pad = vg.VX360Gamepad()
        self._btn = getattr(vg.XUSB_BUTTON, sprint_button) if sprint_button else None
        self._sprint = False

    def set(self, x, y, sprint, turn=0.0):
        self._pad.left_joystick_float(x_value_float=x, y_value_float=y)
        self._pad.right_joystick_float(x_value_float=turn, y_value_float=0.0)
        if self._btn is not None and sprint != self._sprint:
            if sprint:
                self._pad.press_button(button=self._btn)
            else:
                self._pad.release_button(button=self._btn)
            self._sprint = sprint

    def update(self):
        self._pad.update()

    def close(self):
        self._pad.reset()
        self._pad.update()


class VJoyPad:
    """DirectInput joystick via vJoy: X = sideways, Y = forward/backward, sprint = button."""
    def __init__(self, device_id, dll, sprint_button, invert_y, invert_x=False, turn_axis=False):
        from katbridge.vjoy import VJoyDevice
        self._dev = VJoyDevice(device_id, dll, turn_axis=turn_axis)
        self._invert_x = invert_x
        self._btn = sprint_button
        self._invert_y = invert_y
        self._sprint = False
        if self._btn and self._btn > self._dev.buttons:
            print(_("WARNING: vJoy device has only {n} buttons, sprint button {btn} has no effect.").format(
                n=self._dev.buttons, btn=self._btn))

    def set(self, x, y, sprint, turn=0.0):
        self._dev.set_axes(x, y, invert_y=self._invert_y, invert_x=self._invert_x)
        self._dev.set_turn(turn)
        if self._btn and sprint != self._sprint:
            self._dev.set_button(self._btn, sprint)
            self._sprint = sprint

    def update(self):
        pass

    def close(self):
        self._dev.close()


class quiet_native:
    """Suppresses the KAT DLL's console output meanwhile (C level, fd 1 and 2)."""
    def __init__(self, enabled=True):
        self.enabled = enabled

    def __enter__(self):
        self._saved = None
        if self.enabled:
            try:
                sys.stdout.flush()
                sys.stderr.flush()
                self._null = os.open(os.devnull, os.O_WRONLY)
                self._saved = (os.dup(1), os.dup(2))
                os.dup2(self._null, 1)
                os.dup2(self._null, 2)
            except OSError:
                self._saved = None
        return self

    def __exit__(self, *exc):
        if self._saved:
            for name in ("ucrtbase", "msvcrt"):          # flush the DLL's C buffers while still redirected
                try:
                    getattr(ctypes.cdll, name).fflush(None)
                except (OSError, AttributeError):
                    pass
            os.dup2(self._saved[0], 1)
            os.dup2(self._saved[1], 2)
            for fd in (*self._saved, self._null):
                os.close(fd)
        return False


def wait_for_gateway(sdk, serial, timeout=15.0, quiet=True):
    """Like probe.py, query DeviceCount first and wait until Gateway delivers data.
    On first access the KAT DLL sometimes reports 'Get KAT_MASTER_PROCESS_PATH failed'
    until it has found the Gateway process (timing, not a permanent error)."""
    t0 = time.time()
    announced = False
    while time.time() - t0 < timeout:
        with quiet_native(quiet):
            ok = sdk.device_count() > 0 and sdk.walk_state(serial).connected
        if ok:
            return True
        if not announced:
            print(_("Waiting for KAT Gateway / treadmill (max. {s} s) ...").format(s=int(timeout)))
            announced = True
        time.sleep(1.0)
    return False


def main():
    ap = argparse.ArgumentParser(
        description=_("Send KAT walking data to games as a virtual gamepad, vJoy joystick or OpenXR thumbstick."))
    ap.add_argument("--dll", default=os.environ.get("KAT_SDK_DLL", os.path.join(HERE, "lib", "KATSDKWarpper.dll")),
                    help=_("Path to KATSDKWarpper.dll"))
    ap.add_argument("--serial", default="", help=_("Treadmill serial number; empty = first device"))
    ap.add_argument("--dry-run", action="store_true", help=_("Do not create a virtual device, only show the values"))
    ap.add_argument("--backend", choices=["vigem", "vjoy", "openxr"], default="vigem",
                    help=_("vigem = virtual Xbox 360 pad (XInput), vjoy = DirectInput joystick, "
                           "openxr = VR controller thumbstick via the OpenXR layer (openxr-layer/)"))
    ap.add_argument("--xr-heading", choices=["body", "head"], default="body",
                    help=_("openxr: body = walk where the body points, head = walk where you look"))
    ap.add_argument("--xr-stick", "--xr-hand", dest="xr_hand", choices=["left", "right"], default="right",
                    help=_("openxr: stick that receives walking. Walkabout puts the putter in the hand whose stick "
                           "is used"))
    ap.add_argument("--xr-trim", type=float, default=20.0,
                    help=_("openxr: seconds over which the body-to-head alignment is trimmed while walking (0 = off)"))
    ap.add_argument("--xr-yaw-sign", choices=["auto", "normal", "inverted"], default="normal",
                    help=_("openxr: direction of KAT yaw (measured on a C2+E: normal); auto detects it from joint "
                           "head/body turns"))
    ap.add_argument("--xr-deadband", type=float, default=6.0,
                    help=_("openxr: degrees; smaller body-to-head angles (hip sway) barely steer, full effect at "
                           "twice the value"))
    ap.add_argument("--xr-smooth", type=float, default=0.3,
                    help=_("openxr: smoothing of the body-to-head angle in s (0 = off)"))
    ap.add_argument("--xr-output", choices=["stick", "space"], default="stick",
                    help=_("openxr: stick = move the thumbstick, space = shift the play space (the game sees real "
                           "walking, no controller input; games usually do not collide this movement)"))
    ap.add_argument("--xr-speed", type=float, default=1.5,
                    help=_("openxr space: walking speed in the game (m/s) at full deflection"))
    ap.add_argument("--xr-touch", choices=["on", "off"], default="on",
                    help=_("openxr: also report 'thumb on stick' while walking, like real stick use"))
    ap.add_argument("--vjoy-id", type=int, default=1, help=_("vJoy device number"))
    ap.add_argument("--vjoy-dll", default=None, help=_("Path to vJoyInterface.dll (default: standard locations)"))
    ap.add_argument("--vjoy-sprint-button", type=int, default=1, help=_("vJoy button for sprint (0 = none)"))
    ap.add_argument("--vjoy-invert-y", action="store_true",
                    help=_("Invert Y (default like a real stick: forward = low axis value)"))
    ap.add_argument("--vjoy-invert-x", action="store_true", help=_("Invert X (sideways)"))
    ap.add_argument("--rate", type=float, default=100.0, help=_("Poll rate in Hz"))
    D = StickConfig()
    # Defaults per backend: Star Citizen as before, VR (openxr) more direct, see VR_STICK_DEFAULTS
    ap.add_argument("--vmax", type=float, default=None,
                    help=_("Speed (m/s) for full stick deflection (default {d}, openxr 3.0)").format(d=D.vmax))
    ap.add_argument("--deadzone", type=float, default=None,
                    help=_("Dead zone in m/s (default {d}, openxr 0.2)").format(d=D.deadzone))
    ap.add_argument("--expo", type=float, default=None,
                    help=_("Curve, 1 = linear, <1 = more deflection when walking slowly (default {d}, openxr 0.6)")
                    .format(d=D.expo))
    ap.add_argument("--smooth", type=float, default=None,
                    help=_("Smoothing time constant in s, 0 = off (default 0.25, openxr 0.12). The KAT signal is "
                           "stair-shaped; smaller = more direct, larger = calmer"))
    ap.add_argument("--strafe-gain", type=float, default=D.lateral_gain,
                    help=_("Gain for sideways movement (0 = off)"))
    ap.add_argument("--strafe-ratio", type=float, default=D.lateral_ratio,
                    help=_("Sideways values only count if |x| >= ratio*|z| (suppresses spikes while walking; "
                           "0 = off)"))
    ap.add_argument("--strafe-deadzone", type=float, default=D.lateral_deadzone,
                    help=_("Sideways values below this (m/s) are ignored"))
    ap.add_argument("--sprint", choices=sorted(SPRINT_BUTTONS), default="left_thumb",
                    help=_("Button held while walking fast"))
    ap.add_argument("--sprint-on", type=float, default=D.sprint_on, help=_("Sprint starts above this stick deflection"))
    ap.add_argument("--sprint-off", type=float, default=D.sprint_off, help=_("Sprint ends below this stick deflection"))
    YD = YawConfig()
    ap.add_argument("--heading", choices=["on", "off"], default="off",
                    help=_("Rotate the walk direction by the body angle (for games where the headset is only a "
                           "camera). Press R in the console to recenter (now = forward)"))
    ap.add_argument("--heading-invert", action="store_true", help=_("Invert the direction of --heading"))
    ap.add_argument("--yaw", choices=["rate", "offset", "off"], default=YD.mode,
                    help=_("Body turn -> rotation axis (vJoy: Rx, ViGEm: right stick X). rate = turn speed, "
                           "offset = deviation from the start direction, off = disabled"))
    ap.add_argument("--yaw-gain", type=float, default=YD.gain, help=_("Gain for the rotation axis"))
    ap.add_argument("--yaw-rate-max", type=float, default=YD.rate_max, help=_("Degrees/s for full deflection (rate)"))
    ap.add_argument("--yaw-deadzone", type=float, default=YD.rate_deadzone,
                    help=_("Degrees/s below which there is no rotation (rate)"))
    ap.add_argument("--yaw-invert", action="store_true", help=_("Invert the rotation direction"))
    ap.add_argument("--stop-mode", choices=["auto", "motion", "feet", "off"], default="auto",
                    help=_("Standing detection: motion = motionType static, feet = both feet still, auto = either"))
    ap.add_argument("--stop-hold", type=float, default=0.12, help=_("Seconds of standing before movement goes to 0"))
    ap.add_argument("--release", type=float, default=D.release_tau, help=_("Time constant (s) when releasing / standing"))
    ap.add_argument("--show-sdk-messages", action="store_true",
                    help=_("Do not hide the KAT DLL's console messages at startup"))
    ap.add_argument("--log", default=None, help=_("CSV log (time, KAT values, standing, output) for troubleshooting"))
    args = ap.parse_args()
    defaults = VR_STICK_DEFAULTS if args.backend == "openxr" else dict(vmax=D.vmax, deadzone=D.deadzone, expo=D.expo,
                                                                        smooth=0.25)
    for k, v in defaults.items():
        if getattr(args, k) is None:
            setattr(args, k, v)

    try:
        sdk = KatSdk(args.dll)
    except KatSdkError as e:
        sys.exit(_("ERROR: {e}").format(e=e))

    if not wait_for_gateway(sdk, args.serial, quiet=not args.show_sdk_messages):
        print(_("WARNING: Gateway/treadmill not ready after 15 s. Is Gateway running, are the sensors awake? "
                "The bridge keeps running and waits."))

    mapper = StickMapper(StickConfig(
        vmax=args.vmax, deadzone=args.deadzone, expo=args.expo, smooth_tau=args.smooth, release_tau=args.release,
        sprint_on=args.sprint_on, sprint_off=args.sprint_off,
        lateral_gain=args.strafe_gain, lateral_deadzone=args.strafe_deadzone,
        lateral_ratio=args.strafe_ratio,
    ))

    yaw = YawMapper(YawConfig(mode=args.yaw, gain=args.yaw_gain, rate_max=args.yaw_rate_max,
                              rate_deadzone=args.yaw_deadzone, invert=args.yaw_invert))
    gate = StopGate(args.stop_hold)
    heading = HeadingComp(args.heading_invert)
    log = None
    if args.log:
        log = open(args.log, "w", encoding="utf-8")
        log.write("t;connected;vx;vz;yaw;motion;lground;rground;lstatic;rstatic;standing;stop;sx;sy;turn;tick\n")
    t_start = time.perf_counter()

    if args.dry_run:
        pad = DryPad()
    else:
        if args.backend == "openxr":
            from katbridge.xrlayer import XrLayerError, XrLayerPad
            if args.heading == "on":
                print(_("NOTE: --heading on is ignored with --backend openxr (the layer handles direction)."))
                args.heading = "off"
            try:
                # with --log the layer also writes per frame (frames-<exe>.csv); column tick joins both logs
                pad = XrLayerPad(args.xr_heading, args.xr_hand, args.xr_trim, args.xr_yaw_sign, debug=bool(args.log),
                                 deadband=args.xr_deadband, smooth=args.xr_smooth, touch=args.xr_touch == "on",
                                 output=args.xr_output, speed=args.xr_speed)
            except XrLayerError as e:
                sys.exit(_("ERROR: {e}").format(e=e))
        elif args.backend == "vjoy":
            from katbridge.vjoy import VJoyError
            try:
                btn = 0 if args.sprint == "none" else args.vjoy_sprint_button
                pad = VJoyPad(args.vjoy_id, args.vjoy_dll, btn, args.vjoy_invert_y,
                              args.vjoy_invert_x, turn_axis=args.yaw != "off")
            except VJoyError as e:
                sys.exit(_("ERROR: {e}").format(e=e))
        else:
            try:
                pad = ViGEmPad(SPRINT_BUTTONS[args.sprint])
            except ImportError:
                sys.exit(_("ERROR: 'vgamepad' is missing. Install with: pip install vgamepad  (or use --dry-run)"))
            except Exception as e:
                sys.exit(_("ERROR: Cannot create virtual gamepad: {e}\nIs ViGEmBus installed?").format(e=e))

    print(_("Bridge running. Ctrl+C quits. Waiting for treadmill ..."))
    yes, no = _("yes"), _("no")
    width = max(len(yes), len(no))
    period = 1.0 / args.rate
    last = time.perf_counter()
    was_connected = None
    last_print = 0.0
    try:
        while True:
            now = time.perf_counter()
            dt = now - last
            last = now

            s = sdk.walk_state(args.serial)
            if hasattr(pad, "set_body"):
                pad.set_body(s.yaw, s.connected)
            if s.connected != was_connected:
                was_connected = s.connected
                print(_("Treadmill connected: {name}").format(name=s.name) if s.connected else
                      _("Treadmill NOT connected (Gateway started? Sensors paired?)"))
            turn = 0.0
            standing = stop = False
            if s.connected:
                e = s.extra
                standing = is_standing(e.motionType, e.isLeftStatic, e.isRightStatic, args.stop_mode) if e else False
                stop = gate.update(standing, dt)
                x, y, sprint = mapper.update(s.speed[0], s.speed[2], dt, stop=stop)
                turn = yaw.update(s.yaw, dt)
                if args.heading == "on":
                    x, y = heading.apply(x, y, s.yaw)
                if msvcrt and msvcrt.kbhit() and msvcrt.getwch().lower() == "r":
                    heading.recenter(s.yaw)
                    if hasattr(pad, "recenter"):
                        pad.recenter()
                    print("\n" + _("Direction recentered (yaw {yaw:+.1f}).").format(yaw=s.yaw))
            else:
                mapper.reset()
                yaw.reset()
                heading.reset()
                gate.reset()
                x, y, sprint = 0.0, 0.0, False

            pad.set(x, y, sprint, turn)
            pad.update()

            if log:
                e = s.extra
                log.write(f"{now - t_start:.3f};{int(s.connected)};{s.speed[0]:.3f};{s.speed[2]:.3f};{s.yaw:.1f};"
                          f"{e.motionType if e else -1};{e.isLeftGround if e else -1};{e.isRightGround if e else -1};"
                          f"{e.isLeftStatic if e else -1};{e.isRightStatic if e else -1};"
                          f"{int(standing)};{int(stop)};{x:.3f};{y:.3f};{turn:.3f};{getattr(pad, 'last_tick', 0)}\n")

            if args.dry_run and now - last_print > 0.2:
                last_print = now
                print(f"\rKAT x={s.speed[0]:+5.2f} z={s.speed[2]:+5.2f} m/s -> stick x={x:+.2f} y={y:+.2f} "
                      f"turn={turn:+.2f} yaw={s.yaw:+6.1f} rel={heading.rel:+6.1f} "
                      f"stop={(yes if stop else no):<{width}} sprint={(yes if sprint else no):<{width}}   ",
                      end="", flush=True)

            sleep = period - (time.perf_counter() - now)
            if sleep > 0:
                time.sleep(sleep)
    except KeyboardInterrupt:
        print("\n" + _("Quitting ..."))
    finally:
        try:
            pad.set(0.0, 0.0, False, 0.0)
            pad.update()
            pad.close()
            if log:
                log.close()
        finally:
            sdk.unload()


if __name__ == "__main__":
    main()
