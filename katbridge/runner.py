"""The bridge loop shared by bridge.py (console) and gui.py (desktop app).

Bridge(args).open() loads the SDK and creates the output device, step() polls the treadmill once and
sends the result, apply() changes settings while running.
"""

import contextlib
import ctypes
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any

from katbridge.i18n import _
from katbridge.mapping import StickConfig, StickMapper
from katbridge.turn import HeadingComp, StopGate, YawConfig, YawMapper, is_standing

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
VR_STICK_DEFAULTS = {"vmax": 3.0, "deadzone": 0.2, "expo": 0.6, "smooth": 0.12}
FLAT_STICK_DEFAULTS = {
    "vmax": StickConfig.vmax,
    "deadzone": StickConfig.deadzone,
    "expo": StickConfig.expo,
    "smooth": 0.25,
}

# Changing one of these needs a new output device or SDK instance; everything else applies live.
RESTART_KEYS = ("backend", "dry_run", "dll", "serial", "vjoy_id", "vjoy_dll", "vjoy_sprint_button", "sprint", "log")


def stick_defaults(backend):
    return VR_STICK_DEFAULTS if backend == "openxr" else FLAT_STICK_DEFAULTS


def apply_backend_defaults(args):
    """Fills stick options left at None with the defaults of the chosen backend. Returns args."""
    for k, v in stick_defaults(args.backend).items():
        if getattr(args, k) is None:
            setattr(args, k, v)
    return args


class BridgeError(RuntimeError):
    pass


class DryPad:
    """Placeholder without a virtual device: values are only shown."""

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
        self.invert_x = invert_x
        self.invert_y = invert_y
        self._btn = sprint_button
        self._sprint = False
        if self._btn and self._btn > self._dev.buttons:
            print(
                _("WARNING: vJoy device has only {n} buttons, sprint button {btn} has no effect.").format(
                    n=self._dev.buttons, btn=self._btn
                )
            )

    def set(self, x, y, sprint, turn=0.0):
        self._dev.set_axes(x, y, invert_y=self.invert_y, invert_x=self.invert_x)
        self._dev.set_turn(turn)
        if self._btn and sprint != self._sprint:
            self._dev.set_button(self._btn, sprint)
            self._sprint = sprint

    def update(self):
        pass

    def close(self):
        self._dev.close()


class quiet_native:  # noqa: N801 (used like a function)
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
            except (OSError, AttributeError, ValueError):  # no console (pythonw)
                self._saved = None
        return self

    def __exit__(self, *exc):
        if self._saved:
            for name in ("ucrtbase", "msvcrt"):  # flush the DLL's C buffers while still redirected
                with contextlib.suppress(OSError, AttributeError):
                    getattr(ctypes.cdll, name).fflush(None)
            os.dup2(self._saved[0], 1)
            os.dup2(self._saved[1], 2)
            for fd in (*self._saved, self._null):
                os.close(fd)
        return False


def wait_for_gateway(sdk, serial, timeout=15.0, quiet=True, stop=None, say=print):
    """Like probe.py, query DeviceCount first and wait until Gateway delivers data.
    On first access the KAT DLL sometimes reports 'Get KAT_MASTER_PROCESS_PATH failed'
    until it has found the Gateway process (timing, not a permanent error)."""
    t0 = time.time()
    announced = False
    while time.time() - t0 < timeout:
        if stop is not None and stop():
            return False
        with quiet_native(quiet):
            ok = sdk.device_count() > 0 and sdk.walk_state(serial).connected
        if ok:
            return True
        if not announced:
            say(_("Waiting for KAT Gateway / treadmill (max. {s} s) ...").format(s=int(timeout)))
            announced = True
        time.sleep(1.0)
    return False


@dataclass
class Status:
    """Result of one step(), for display."""

    connected: bool = False
    name: str = ""
    vx: float = 0.0
    vz: float = 0.0
    yaw: float = 0.0
    x: float = 0.0
    y: float = 0.0
    turn: float = 0.0
    standing: bool = False
    stop: bool = False
    sprint: bool = False
    rel: float = 0.0


def stick_config(args):
    return StickConfig(
        vmax=args.vmax,
        deadzone=args.deadzone,
        expo=args.expo,
        smooth_tau=args.smooth,
        release_tau=args.release,
        sprint_on=args.sprint_on,
        sprint_off=args.sprint_off,
        lateral_gain=args.strafe_gain,
        lateral_deadzone=args.strafe_deadzone,
        lateral_ratio=args.strafe_ratio,
    )


def yaw_config(args):
    return YawConfig(
        mode=args.yaw,
        gain=args.yaw_gain,
        rate_max=args.yaw_rate_max,
        rate_deadzone=args.yaw_deadzone,
        invert=args.yaw_invert,
    )


def xr_options(args):
    return {
        "heading": args.xr_heading,
        "hand": args.xr_hand,
        "trim": args.xr_trim,
        "yaw_sign": args.xr_yaw_sign,
        "debug": bool(args.log),
        "deadband": args.xr_deadband,
        "smooth": args.xr_smooth,
        "touch": args.xr_touch == "on",
        "output": args.xr_output,
        "speed": args.xr_speed,
        "gesture": args.xr_gesture == "on",
    }


class Bridge:
    def __init__(self, args, sdk=None, say=print, session=None):
        self.args = apply_backend_defaults(args)
        self.session = session  # stats.Session, counts and stores the walking
        self.sdk = sdk
        self.pad: Any = None
        self.say = say
        self.mapper = StickMapper(stick_config(self.args))  # ValueError if vmax <= deadzone
        self.yaw = YawMapper(yaw_config(self.args))
        self.gate = StopGate(self.args.stop_hold)
        self.heading = HeadingComp(self.args.heading_invert)
        self.status = Status()
        self._was_connected = None
        self._log = None
        self._t_start = time.perf_counter()

    def open(self, wait=True, stop=None):
        """Loads the SDK (unless given) and creates the output device. Raises BridgeError."""
        a = self.args
        if self.sdk is None:
            from katbridge.sdk import KatSdk, KatSdkError

            try:
                self.sdk = KatSdk(a.dll)
            except KatSdkError as e:
                raise BridgeError(str(e)) from e
        if wait and not wait_for_gateway(self.sdk, a.serial, quiet=not a.show_sdk_messages, stop=stop, say=self.say):
            if stop is not None and stop():
                return
            self.say(
                _(
                    "WARNING: Gateway/treadmill not ready after 15 s. Is Gateway running, are the sensors awake? "
                    "The bridge keeps running and waits."
                )
            )
        self.pad = self._create_pad()
        if a.log:
            self._log = open(a.log, "w", encoding="utf-8")  # noqa: SIM115 (closed in close())
            self._log.write(
                "t;connected;vx;vz;yaw;motion;lground;rground;lstatic;rstatic;standing;stop;sx;sy;turn;tick\n"
            )

    def _create_pad(self):
        a = self.args
        if a.dry_run:
            return DryPad()
        if a.backend == "openxr":
            from katbridge.xrlayer import XrLayerError, XrLayerPad

            if a.heading == "on":
                self.say(_("NOTE: --heading on is ignored with --backend openxr (the layer handles direction)."))
                a.heading = "off"
            try:
                # with --log the layer also writes per frame (frames-<exe>.csv); column tick joins both logs
                return XrLayerPad(**xr_options(a))
            except XrLayerError as e:
                raise BridgeError(str(e)) from e
        if a.backend == "vjoy":
            from katbridge.vjoy import VJoyError

            try:
                btn = 0 if a.sprint == "none" else a.vjoy_sprint_button
                return VJoyPad(a.vjoy_id, a.vjoy_dll, btn, a.vjoy_invert_y, a.vjoy_invert_x, turn_axis=a.yaw != "off")
            except VJoyError as e:
                raise BridgeError(str(e)) from e
        try:
            return ViGEmPad(SPRINT_BUTTONS[a.sprint])
        except ImportError as e:
            raise BridgeError(_("'vgamepad' is missing. Install with: pip install vgamepad  (or use --dry-run)")) from e
        except Exception as e:
            raise BridgeError(_("Cannot create virtual gamepad: {e}\nIs ViGEmBus installed?").format(e=e)) from e

    def apply(self, args):
        """Takes over new settings while running. Returns False if they need a restart (see RESTART_KEYS);
        then nothing is changed. Raises ValueError for invalid stick settings."""
        args = apply_backend_defaults(args)
        if any(getattr(args, k) != getattr(self.args, k) for k in RESTART_KEYS):
            return False
        if self.args.backend == "openxr":
            args.heading = "off"
        self.mapper.set_config(stick_config(args))
        self.yaw.cfg = yaw_config(args)
        if args.yaw != self.args.yaw:
            self.yaw.reset()
        self.gate.hold_s = args.stop_hold
        self.heading.invert = args.heading_invert
        if hasattr(self.pad, "configure"):
            self.pad.configure(**xr_options(args))
        if isinstance(self.pad, VJoyPad):
            self.pad.invert_x, self.pad.invert_y = args.vjoy_invert_x, args.vjoy_invert_y
        self.args = args
        return True

    def recenter(self):
        self.heading.recenter(self.status.yaw)
        if hasattr(self.pad, "recenter"):
            self.pad.recenter()

    def step(self, dt):
        """Polls the treadmill once and sends the result. Returns the Status."""
        a = self.args
        s = self.sdk.walk_state(a.serial)
        if hasattr(self.pad, "set_body"):
            self.pad.set_body(s.yaw, s.connected)
        if s.connected != self._was_connected:
            self._was_connected = s.connected
            self.say(
                _("Treadmill connected: {name}").format(name=s.name)
                if s.connected
                else _("Treadmill NOT connected (Gateway started? Sensors paired?)")
            )
        turn = 0.0
        standing = stop = False
        if s.connected:
            e = s.extra
            standing = is_standing(e.motionType, e.isLeftStatic, e.isRightStatic, a.stop_mode) if e else False
            stop = self.gate.update(standing, dt)
            x, y, sprint = self.mapper.update(s.speed[0], s.speed[2], dt, stop=stop)
            turn = self.yaw.update(s.yaw, dt)
            if a.heading == "on":
                x, y = self.heading.apply(x, y, s.yaw)
        else:
            self.mapper.reset()
            self.yaw.reset()
            self.heading.reset()
            self.gate.reset()
            x, y, sprint = 0.0, 0.0, False

        self.pad.set(x, y, sprint, turn)
        self.pad.update()
        if self.session is not None:
            self.session.update(s, standing, dt)
            self.save_session(only_if_due=True)
        self.status = Status(
            s.connected, s.name, s.speed[0], s.speed[2], s.yaw, x, y, turn, standing, stop, sprint, self.heading.rel
        )
        if self._log:
            e = s.extra
            self._log.write(
                f"{time.perf_counter() - self._t_start:.3f};{int(s.connected)};{s.speed[0]:.3f};{s.speed[2]:.3f};"
                f"{s.yaw:.1f};{e.motionType if e else -1};{e.isLeftGround if e else -1};"
                f"{e.isRightGround if e else -1};{e.isLeftStatic if e else -1};{e.isRightStatic if e else -1};"
                f"{int(standing)};{int(stop)};{x:.3f};{y:.3f};{turn:.3f};{getattr(self.pad, 'last_tick', 0)}\n"
            )
        return self.status

    def save_session(self, only_if_due=False):
        """Stores the statistics; a full or write-protected disk must not stop the walking."""
        if self.session is None:
            return
        try:
            if only_if_due:
                self.session.save_if_due()
            else:
                self.session.save()
        except OSError as e:
            self.say(_("Cannot save statistics: {e}").format(e=e))

    def run(self, stop, on_status=None):
        """Loop at args.rate until stop() returns True."""
        last = time.perf_counter()
        while not stop():
            now = time.perf_counter()
            dt = now - last
            last = now
            st = self.step(dt)
            if on_status:
                on_status(st)
            sleep = 1.0 / self.args.rate - (time.perf_counter() - now)
            if sleep > 0:
                time.sleep(sleep)

    def close(self, keep_sdk=False):
        """Releases the output device and the SDK. keep_sdk=True returns the still loaded SDK instead, for a
        restart with other settings (the KAT DLL is not meant to be loaded twice)."""
        sdk = self.sdk
        self.save_session()
        try:
            if self.pad is not None:
                self.pad.set(0.0, 0.0, False, 0.0)
                self.pad.update()
                self.pad.close()
                self.pad = None
            if self._log:
                self._log.close()
                self._log = None
        finally:
            self.sdk = None
            if sdk is not None and not keep_sdk:
                sdk.unload()
                sdk = None
        return sdk


class Worker(threading.Thread):
    """Runs a Bridge in the background for the desktop app. update() and recenter() may be called from
    any thread; the worker applies them between two steps and restarts the bridge if a setting needs it."""

    def __init__(self, args, say=print, sdk=None, session=None):
        super().__init__(daemon=True)
        self.args = args
        self.session = session  # assign another one to begin a new session while running
        self.say = say
        self.status = Status()
        self.state = "starting"  # starting, running, stopped, error
        self._sdk = sdk
        self._halt = threading.Event()
        self._lock = threading.Lock()
        self._pending = None
        self._recenter = False

    def stop(self):
        self._halt.set()

    def update(self, args):
        with self._lock:
            self._pending = args

    def recenter(self):
        self._recenter = True

    def _open(self, args, sdk, wait):
        self.state = "starting"
        bridge = Bridge(args, sdk=sdk, say=self.say, session=self.session)
        try:
            bridge.open(wait=wait, stop=self._halt.is_set)
        except BaseException:
            bridge.close()
            raise
        if self._halt.is_set():
            bridge.close()
            return None
        self.state = "running"
        return bridge

    def run(self):
        bridge = None
        failed = False
        try:
            bridge = self._open(self.args, self._sdk, wait=True)
            last = time.perf_counter()
            while bridge is not None and not self._halt.is_set():
                with self._lock:
                    args, self._pending = self._pending, None
                if args is not None:
                    try:
                        applied = bridge.apply(args)
                    except ValueError as e:
                        self.say(_("Setting not applied: {e}").format(e=e))
                        applied = True
                    if not applied:
                        self.say(_("Restarting the bridge for the new settings ..."))
                        sdk = bridge.close(keep_sdk=args.dll == bridge.args.dll)
                        bridge = None
                        bridge = self._open(args, sdk, wait=False)
                        last = time.perf_counter()
                        continue
                session = self.session
                if session is not bridge.session:
                    bridge.save_session()
                    bridge.session = session
                if self._recenter:
                    self._recenter = False
                    bridge.recenter()
                    self.say(_("Direction recentered (yaw {yaw:+.1f}).").format(yaw=bridge.status.yaw))
                now = time.perf_counter()
                dt = now - last
                last = now
                self.status = bridge.step(dt)
                sleep = 1.0 / bridge.args.rate - (time.perf_counter() - now)
                if sleep > 0:
                    self._halt.wait(sleep)
        except (BridgeError, ValueError) as e:
            failed = True
            self.say(_("ERROR: {e}").format(e=e))
        except Exception as e:  # noqa: BLE001 (keep the app alive and show what happened)
            failed = True
            self.say(_("ERROR: {e}").format(e=f"{type(e).__name__}: {e}"))
        finally:
            if bridge is not None:
                bridge.close()
            self.status = Status()
            self.state = "error" if failed else "stopped"
