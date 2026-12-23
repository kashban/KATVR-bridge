"""Tests for the bridge loop (katbridge.runner), the profile store (katbridge.config) and the desktop app (gui.py),
with a fake KAT SDK instead of the treadmill."""

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import bridge
from katbridge import config, runner, theme


def walk(connected=True, vx=0.0, vz=0.0, yaw=0.0, motion=4, lstatic=0, rstatic=0, name="KATWalkC2"):
    extra = SimpleNamespace(
        motionType=motion, isLeftStatic=lstatic, isRightStatic=rstatic, isLeftGround=1, isRightGround=0
    )
    return SimpleNamespace(connected=connected, name=name, speed=(vx, 0.0, vz), yaw=yaw, extra=extra)


class FakeSdk:
    def __init__(self, *states, count=1):
        self.states = list(states) or [walk()]
        self.count = count
        self.unloaded = False
        self.polls = 0

    def device_count(self):
        return self.count

    def walk_state(self, serial=""):
        self.polls += 1
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def unload(self):
        self.unloaded = True


class FakeXrPad(runner.DryPad):
    def __init__(self):
        super().__init__()
        self.options = None
        self.recentered = 0
        self.body = None

    def configure(self, **kw):
        self.options = kw

    def recenter(self):
        self.recentered += 1

    def set_body(self, yaw, connected):
        self.body = (yaw, connected)


def parse(*argv):
    return bridge.build_parser().parse_args(["--dry-run", *argv])


def make(*argv, sdk=None, msgs=None):
    b = runner.Bridge(parse(*argv), sdk=sdk or FakeSdk(), say=(msgs.append if msgs is not None else lambda m: None))
    b.open(wait=False)
    return b


class DefaultsTest(unittest.TestCase):
    def test_backend_defaults(self):
        a = runner.apply_backend_defaults(parse("--backend", "openxr"))
        self.assertEqual((a.vmax, a.deadzone, a.expo, a.smooth), (3.0, 0.2, 0.6, 0.12))
        a = runner.apply_backend_defaults(parse())
        self.assertEqual((a.vmax, a.deadzone, a.expo, a.smooth), (4.0, 0.3, 1.0, 0.25))
        a = runner.apply_backend_defaults(parse("--backend", "openxr", "--vmax", "5"))
        self.assertEqual(a.vmax, 5.0)

    def test_xr_options(self):
        o = runner.xr_options(parse("--xr-stick", "left", "--xr-touch", "off", "--xr-gesture", "off", "--log", "x"))
        self.assertEqual((o["hand"], o["touch"], o["gesture"], o["debug"]), ("left", False, False, True))
        o = runner.xr_options(parse())
        self.assertEqual(
            (o["hand"], o["touch"], o["gesture"], o["debug"], o["output"]), ("left", True, False, False, "stick")
        )

    def test_parser_defaults_documented(self):
        a = bridge.build_parser().parse_args([])
        self.assertEqual(
            (a.backend, a.xr_hand, a.xr_heading, a.xr_output, a.xr_gesture, a.rate),
            ("vigem", "left", "body", "stick", "off", 100.0),
        )
        self.assertIsNone(a.vmax)


class BridgeTest(unittest.TestCase):
    def test_walk_forward(self):
        msgs = []
        b = make("--smooth", "0", sdk=FakeSdk(walk(vz=2.15)), msgs=msgs)
        st = b.step(0.01)
        self.assertTrue(st.connected)
        self.assertEqual(st.name, "KATWalkC2")
        self.assertAlmostEqual(st.y, 0.5)
        self.assertAlmostEqual(b.pad.y, 0.5)
        self.assertAlmostEqual(st.vz, 2.15)
        b.step(0.01)
        self.assertEqual(len(msgs), 1)  # "connected" only once
        self.assertIn("KATWalkC2", msgs[0])

    def test_standing_and_disconnect(self):
        sdk = FakeSdk(walk(vz=3.0), walk(vz=3.0, motion=0), walk(vz=3.0, motion=0), walk(connected=False))
        msgs = []
        b = make("--smooth", "0", "--release", "0", "--stop-hold", "0.015", sdk=sdk, msgs=msgs)
        self.assertGreater(b.step(0.01).y, 0.5)
        st = b.step(0.01)
        self.assertTrue(st.standing)
        self.assertFalse(st.stop)  # 0.01 s < stop_hold
        st = b.step(0.01)
        self.assertTrue(st.stop)
        self.assertEqual(st.y, 0.0)
        st = b.step(0.01)
        self.assertFalse(st.connected)
        self.assertEqual((st.x, st.y, st.sprint), (0.0, 0.0, False))
        self.assertEqual(len(msgs), 2)

    def test_no_extra_data_never_standing(self):
        s = walk(vz=3.0, motion=0)
        s.extra = None
        st = make("--smooth", "0", sdk=FakeSdk(s)).step(0.01)
        self.assertFalse(st.standing)
        self.assertGreater(st.y, 0.5)

    def test_heading_and_yaw(self):
        b = make("--smooth", "0", "--heading", "on", "--yaw", "rate", sdk=FakeSdk(walk(vz=5.0), walk(vz=5.0, yaw=90.0)))
        b.step(0.01)
        st = b.step(0.01)
        self.assertAlmostEqual(st.x, 1.0, places=3)
        self.assertAlmostEqual(st.rel, 90.0)
        self.assertGreater(st.turn, 0.0)
        b.recenter()
        self.assertEqual(b.heading.ref, 90.0)

    def test_apply_live(self):
        b = make("--smooth", "0")
        self.assertTrue(
            b.apply(
                parse("--smooth", "0", "--vmax", "2.3", "--stop-hold", "0.3", "--heading-invert", "--yaw", "offset")
            )
        )
        self.assertEqual(b.mapper.cfg.vmax, 2.3)
        self.assertEqual(b.gate.hold_s, 0.3)
        self.assertTrue(b.heading.invert)
        self.assertEqual(b.yaw.cfg.mode, "offset")
        self.assertEqual(b.args.vmax, 2.3)

    def test_apply_needs_restart(self):
        b = make()
        for argv in (["--backend", "vjoy"], ["--serial", "X"], ["--sprint", "a"], ["--vjoy-id", "2"]):
            self.assertFalse(b.apply(parse(*argv)), argv)
        self.assertEqual(b.args.backend, "vigem")
        b2 = runner.Bridge(bridge.build_parser().parse_args([]), sdk=FakeSdk())
        self.assertFalse(b2.apply(parse()))  # dry_run differs

    def test_apply_invalid(self):
        b = make()
        with self.assertRaises(ValueError):
            b.apply(parse("--vmax", "0.1", "--deadzone", "0.2"))
        self.assertEqual(b.mapper.cfg.vmax, 4.0)

    def test_apply_xr_pad_and_vjoy(self):
        b = make("--backend", "openxr", "--heading", "on")
        b.pad = FakeXrPad()
        self.assertTrue(b.apply(parse("--backend", "openxr", "--heading", "on", "--xr-gesture", "off")))
        self.assertEqual(b.args.heading, "off")  # the layer handles direction
        self.assertFalse(b.pad.options["gesture"])
        b.step(0.01)
        self.assertEqual(b.pad.body, (0.0, True))
        b.recenter()
        self.assertEqual(b.pad.recentered, 1)

        v = make()
        v.pad = runner.VJoyPad.__new__(runner.VJoyPad)
        v.pad.invert_x = v.pad.invert_y = False
        v.apply(parse("--vjoy-invert-x", "--vjoy-invert-y"))
        self.assertEqual((v.pad.invert_x, v.pad.invert_y), (True, True))

    def test_log_and_close(self):
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, "log.csv")
            sdk = FakeSdk(walk(vz=1.0))
            b = make("--log", path, sdk=sdk)
            b.step(0.01)
            self.assertIs(b.close(keep_sdk=True), sdk)
            self.assertFalse(sdk.unloaded)
            self.assertIsNone(b.pad)
            lines = open(path, encoding="utf-8").read().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith("t;connected"))
            self.assertEqual(lines[1].split(";")[1], "1")
            b2 = make(sdk=sdk)
            self.assertIsNone(b2.close())
            self.assertTrue(sdk.unloaded)
        finally:
            shutil.rmtree(d)

    def test_open_waits_for_gateway(self):
        msgs = []
        sdk = FakeSdk(walk(connected=False), count=0)
        b = runner.Bridge(parse(), sdk=sdk, say=msgs.append)
        b.open(wait=True, stop=lambda: sdk.polls >= 0 and len(msgs) > 0)
        self.assertIsNone(b.pad)  # stopped while waiting
        self.assertEqual(len(msgs), 1)
        b = runner.Bridge(parse(), sdk=FakeSdk(walk()), say=msgs.append)
        b.open(wait=True)
        self.assertIsInstance(b.pad, runner.DryPad)

    def test_wait_for_gateway_timeout(self):
        msgs = []
        sdk = FakeSdk(walk(connected=False))
        self.assertFalse(runner.wait_for_gateway(sdk, "", timeout=0.0, say=msgs.append))
        self.assertTrue(runner.wait_for_gateway(FakeSdk(walk()), "", timeout=5.0, say=msgs.append))
        self.assertEqual(msgs, [])

    def test_run_loop(self):
        b = make()
        seen = []
        b.run(lambda: len(seen) >= 3, seen.append)
        self.assertEqual(len(seen), 3)


class WorkerTest(unittest.TestCase):
    def wait(self, cond, timeout=3.0):
        t0 = time.time()
        while not cond():
            if time.time() - t0 > timeout:
                self.fail("timeout")
            time.sleep(0.01)

    def test_lifecycle(self):
        msgs = []
        lock = threading.Lock()

        def say(m):
            with lock:
                msgs.append(m)

        sdk = FakeSdk(walk(vz=2.0))
        w = runner.Worker(parse("--smooth", "0"), say=say, sdk=sdk)
        w.start()
        self.wait(lambda: w.state == "running" and w.status.connected)
        self.assertGreater(w.status.y, 0.0)
        w.update(parse("--smooth", "0", "--vmax", "2.0"))
        self.wait(lambda: abs(w.status.y - 1.0) < 1e-6)
        w.recenter()
        self.wait(lambda: len(msgs) == 2)  # connected, recentered
        w.update(parse("--smooth", "0", "--vmax", "0.1", "--deadzone", "0.2"))  # invalid: keeps running
        self.wait(lambda: len(msgs) == 3)
        self.assertEqual(w.state, "running")
        w.update(parse("--smooth", "0", "--backend", "vjoy"))  # restart, keeps the SDK
        self.wait(lambda: len(msgs) == 5 and w.state == "running")  # restarting, connected
        self.assertFalse(sdk.unloaded)
        w.stop()
        w.join(2.0)
        self.assertEqual(w.state, "stopped")
        self.assertTrue(sdk.unloaded)
        self.assertFalse(w.status.connected)

    def test_errors(self):
        msgs = []
        w = runner.Worker(parse("--vmax", "0.1", "--deadzone", "0.2"), say=msgs.append, sdk=FakeSdk())
        w.start()
        w.join(2.0)
        self.assertEqual(w.state, "error")
        self.assertEqual(len(msgs), 1)

        class Broken(FakeSdk):
            def walk_state(self, serial=""):
                raise RuntimeError("boom")

        msgs = []
        w = runner.Worker(parse(), say=msgs.append, sdk=Broken(count=1))
        w.start()
        w.join(2.0)
        self.assertEqual(w.state, "error")
        self.assertIn("RuntimeError: boom", msgs[-1])

    def test_stop_while_waiting(self):
        sdk = FakeSdk(walk(connected=False), count=0)
        w = runner.Worker(parse(), say=lambda m: None, sdk=sdk)
        w.start()
        w.stop()
        w.join(3.0)
        self.assertFalse(w.is_alive())
        self.assertEqual(w.state, "stopped")


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "sub", "config.json")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_missing_and_broken(self):
        self.assertEqual(config.load(self.path), config.empty())
        os.makedirs(os.path.dirname(self.path))
        for content in ("{broken", "[]", '{"profiles": {}}', '{"profiles": []}'):
            with open(self.path, "w") as f:
                f.write(content)
            self.assertEqual(config.load(self.path), config.empty(), content)

    def test_roundtrip_and_repair(self):
        data = {
            "profile": "VR",
            "autostart": True,
            "weight": 80.0,
            "distance_scale": 0.7,
            "profiles": {"VR": {"backend": "openxr"}, "Flat": {}},
        }
        config.save(data, self.path)
        self.assertFalse(os.path.exists(self.path + ".tmp"))
        self.assertEqual(config.load(self.path), data)
        with open(self.path, "w") as f:
            json.dump({"profile": "gone", "profiles": {"A": {"vmax": 2}, "B": 3}}, f)
        d = config.load(self.path)
        self.assertEqual((d["profile"], list(d["profiles"]), d["autostart"]), ("A", ["A"], False))

    def test_path(self):
        os.environ["KATBRIDGE_CONFIG"] = self.path
        try:
            self.assertEqual(config.config_path(), self.path)
            config.save(config.empty())
            self.assertTrue(os.path.exists(self.path))
        finally:
            del os.environ["KATBRIDGE_CONFIG"]
        self.assertTrue(config.config_path().endswith(os.path.join("KatBridge", "config.json")))

    def test_args(self):
        p = bridge.build_parser()
        a = config.args_from(p, {"vmax": 2.5, "unknown": 1, "xr_hand": "right"})
        self.assertEqual((a.vmax, a.xr_hand, a.backend), (2.5, "right", "vigem"))
        self.assertFalse(hasattr(a, "unknown"))
        self.assertEqual(config.changed_values(p, a, ["vmax", "xr_hand", "backend"]), {"vmax": 2.5, "xr_hand": "right"})


try:
    import tkinter

    _root = tkinter.Tk()
    _root.destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False


@unittest.skipUnless(HAVE_TK, "no Tk display")
class GuiTest(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        import gui

        self.gui = gui
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "config.json")
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = gui.App(self.root, self.path)

    def tearDown(self):
        try:
            self.app.quit()
        except Exception:
            pass
        shutil.rmtree(self.dir)

    def saved(self):
        self.app.apply()
        return config.load(self.path)

    def test_fields_match_parser(self):
        p = bridge.build_parser()
        actions = {a.dest: a for a in p._actions}
        for _tab, dest, kind, _label, opt in self.gui.fields():
            self.assertIn(dest, actions)
            if kind in ("choice", "onoff"):
                self.assertEqual(sorted(v for v, _l in opt), sorted(actions[dest].choices), dest)

    def test_defaults_and_backend_switch(self):
        a = self.app
        self.assertEqual(a.vars["backend"].get(), "vigem")
        self.assertEqual(a.vars["vmax"].get(), 4.0)
        a.vars["backend"].set("openxr")
        self.assertEqual(a.vars["vmax"].get(), 3.0)  # followed the backend default
        self.assertEqual(self.saved()["profiles"]["Default"], {"backend": "openxr"})
        a.vars["vmax"].set(5.0)
        a.vars["backend"].set("vigem")
        self.assertEqual(a.vars["vmax"].get(), 5.0)  # changed by the user: kept
        self.assertEqual(a.vars["smooth"].get(), 0.25)
        self.assertEqual(self.saved()["profiles"]["Default"], {"vmax": 5.0})

    def test_collect(self):
        a = self.app
        a.vars["xr_gesture"].set(False)
        a.vars["dll"].set("  ")
        a.vars["log"].set("")
        a.vars["serial"].set("")
        args = a.collect()
        self.assertEqual(args.xr_gesture, "off")
        self.assertEqual(args.dll, a.defaults_ns.dll)
        self.assertIsNone(args.log)
        self.assertEqual(args.serial, "")
        a.vars["vmax"].set("abc")
        self.assertIsNone(a.collect())
        a.apply()  # half-typed: nothing saved, no exception

    def test_choice_widget(self):
        a = self.app
        a.vars["xr_hand"].set("right")
        box = [w for w in a.root.winfo_children()]  # widgets exist
        self.assertTrue(box)
        self.assertEqual(self.saved()["profiles"]["Default"], {"xr_hand": "right"})

    def test_profiles(self):
        g, a = self.gui, self.app
        a.vars["vmax"].set(2.0)
        a.apply()
        orig = g.simpledialog.askstring, g.messagebox.askyesno
        try:
            g.simpledialog.askstring = lambda *x, **k: "  VR  "
            a.new_profile()
            self.assertEqual(a.data["profile"], "VR")
            self.assertEqual(a.data["profiles"]["VR"], {"vmax": 2.0})
            g.simpledialog.askstring = lambda *x, **k: ""
            a.new_profile()
            self.assertEqual(len(a.data["profiles"]), 2)
            a.reset_profile()
            self.assertEqual(a.vars["vmax"].get(), 4.0)
            g.messagebox.askyesno = lambda *x, **k: False
            a.delete_profile()
            self.assertEqual(len(a.data["profiles"]), 2)
            g.messagebox.askyesno = lambda *x, **k: True
            a.delete_profile()
            self.assertEqual(list(a.data["profiles"]), ["Default"])
            self.assertEqual(a.vars["vmax"].get(), 2.0)
            a.delete_profile()  # the last profile stays
            self.assertEqual(list(a.data["profiles"]), ["Default"])
        finally:
            g.simpledialog.askstring, g.messagebox.askyesno = orig
        a.autostart_var.set(True)
        a._save_autostart()
        self.assertTrue(config.load(self.path)["autostart"])

    def test_main_shows_the_complete_window(self):
        seen = []

        def mainloop(root):
            seen.append((root.state(), [type(w).__name__ for w in root.winfo_children()]))
            root.destroy()

        env = {"KATBRIDGE_CONFIG": os.path.join(self.dir, "main.json")}
        with mock.patch.dict(os.environ, env), mock.patch.object(self.gui.tk.Tk, "mainloop", mainloop):
            self.gui.main()
        state, children = seen[0]
        self.assertEqual(state, "normal")
        self.assertNotIn("Splash", children)
        self.assertIn("Lane", children)

    def test_start_stop_and_live_view(self):
        a = self.app
        started = []

        class FakeWorker:
            def __init__(self, args, say, session):
                self.args, self.say, self.session = args, say, session
                self.state = "running"
                self.alive = True
                self.status = runner.Status(True, "KATWalkC2", 0.1, 2.0, 15.0, 0.25, 0.5)
                self.updates = []

            def start(self):
                started.append(self.args)

            def is_alive(self):
                return self.alive

            def stop(self):
                self.alive = False
                self.state = "stopped"

            def update(self, args):
                self.updates.append(args)

            def recenter(self):
                self.say("recentered")

            def join(self, t):
                pass

        orig = self.gui.Worker
        self.gui.Worker = FakeWorker
        try:
            a.toggle()
            self.assertEqual(len(started), 1)
            a.vars["vmax"].set(3.3)
            a.apply()
            self.assertEqual(a.worker.updates[-1].vmax, 3.3)
            a.recenter()
            a._poll()
            self.assertIn("recentered", a.log.get("1.0", "end"))
            self.assertIn("KATWalkC2", a.live_lbl.cget("text"))
            self.assertEqual(a.canvas.coords(a.dot), [a.centre + 0.25 * a.reach, a.centre - 0.5 * a.reach])
            self.assertEqual(a.lane.color, theme.YELLOW)
            self.assertGreater(a.lane.offset, 0.0)  # moves with the walking speed
            self.assertEqual(a.start_btn.cget("text"), self.gui._("Stop"))
            a.toggle()
            a._poll()
            self.assertEqual(a.start_btn.cget("text"), self.gui._("Start"))
            self.assertEqual(a.canvas.coords(a.dot), [a.centre, a.centre])
            self.assertEqual(a.lane.color, theme.LINE)
        finally:
            self.gui.Worker = orig


class FakeVg:
    """Stand-in for the vgamepad module."""

    class XUSB_BUTTON:
        XUSB_GAMEPAD_A = "A"
        XUSB_GAMEPAD_LEFT_THUMB = "LT"

    def __init__(self):
        self.calls = []
        outer = self

        class Pad:
            def __getattr__(self, name):
                return lambda **kw: outer.calls.append((name, kw))

        self.VX360Gamepad = Pad


class PadTest(unittest.TestCase):
    def test_vigem_pad(self):
        vg = FakeVg()
        with mock.patch.dict("sys.modules", {"vgamepad": vg}):
            p = runner.ViGEmPad("XUSB_GAMEPAD_A")
            p.set(0.5, -0.25, False, 0.75)
            self.assertEqual(
                vg.calls,
                [
                    ("left_joystick_float", {"x_value_float": 0.5, "y_value_float": -0.25}),
                    ("right_joystick_float", {"x_value_float": 0.75, "y_value_float": 0.0}),
                ],
            )
            vg.calls.clear()
            p.set(0, 0, True)
            p.set(0, 0, True)
            p.set(0, 0, False)
            presses = [c for c in vg.calls if "button" in c[0]]
            self.assertEqual(presses, [("press_button", {"button": "A"}), ("release_button", {"button": "A"})])
            vg.calls.clear()
            p.update()
            p.close()
            self.assertEqual([c[0] for c in vg.calls], ["update", "reset", "update"])
            q = runner.ViGEmPad(None)
            vg.calls.clear()
            q.set(0, 0, True)
            self.assertFalse([c for c in vg.calls if "button" in c[0]])

    def test_vjoy_pad(self):
        dev = mock.MagicMock()
        dev.buttons = 2
        with mock.patch("katbridge.vjoy.VJoyDevice", return_value=dev) as cls, mock.patch("builtins.print") as pr:
            p = runner.VJoyPad(3, "x.dll", 5, True, invert_x=True, turn_axis=True)
            cls.assert_called_once_with(3, "x.dll", turn_axis=True)
            self.assertEqual(pr.call_count, 1)  # button 5 > 2 buttons
            runner.VJoyPad(3, None, 2, False)
            runner.VJoyPad(3, None, 0, False)
            self.assertEqual(pr.call_count, 1)
            self.assertFalse(cls.call_args.kwargs["turn_axis"])
        p.set(0.1, 0.2, True, 0.3)
        p.set(0.1, 0.2, True, 0.3)
        p.set(0.1, 0.2, False)
        dev.set_axes.assert_called_with(0.1, 0.2, invert_y=True, invert_x=True)
        dev.set_turn.assert_called_with(0.0)
        self.assertEqual(dev.set_button.call_args_list, [mock.call(5, True), mock.call(5, False)])
        q = runner.VJoyPad.__new__(runner.VJoyPad)
        q._dev, q.invert_x, q.invert_y, q._btn, q._sprint = mock.MagicMock(), False, False, 0, False
        q.set(0, 0, True)
        q._dev.set_button.assert_not_called()
        p.update()
        p.close()
        dev.close.assert_called_once_with()

    def test_quiet_native(self):
        calls = []

        def fail(fd):
            raise OSError()

        fake_os = SimpleNamespace(
            devnull=os.devnull,
            O_WRONLY=os.O_WRONLY,
            open=lambda *a: calls.append(("open",) + a) or 7,
            dup=lambda fd: calls.append(("dup", fd)) or 10 + fd,
            dup2=lambda a, b: calls.append(("dup2", a, b)),
            close=lambda fd: calls.append(("close", fd)),
        )
        with mock.patch.object(runner, "os", fake_os):
            with runner.quiet_native(False):
                pass
            self.assertEqual(calls, [])
            with runner.quiet_native():
                self.assertEqual(calls[1:], [("dup", 1), ("dup", 2), ("dup2", 7, 1), ("dup2", 7, 2)])
                calls.clear()
            self.assertEqual(calls, [("dup2", 11, 1), ("dup2", 12, 2), ("close", 11), ("close", 12), ("close", 7)])
            calls.clear()
            fake_os.dup = fail
            with runner.quiet_native():
                pass
            self.assertEqual([c for c in calls if c[0] != "open"], [])

    def test_wait_for_gateway_loop(self):
        msgs, sleeps = [], []
        with mock.patch.object(runner.time, "sleep", sleeps.append):
            ok = runner.wait_for_gateway(FakeSdk(walk(), count=0), "", timeout=0.05, say=msgs.append)
        self.assertFalse(ok)  # connected but no device: not ready
        self.assertGreater(len(sleeps), 1)
        self.assertEqual(set(sleeps), {1.0})
        self.assertEqual(len(msgs), 1)  # announced once

    def test_status_defaults(self):
        self.assertEqual(
            runner.Status(), runner.Status(False, "", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False, False, False, 0.0)
        )


class CreatePadTest(unittest.TestCase):
    def setUp(self):
        self.msgs = []

    def bridge(self, *argv):
        return runner.Bridge(bridge.build_parser().parse_args(list(argv)), sdk=FakeSdk(), say=self.msgs.append)

    def test_openxr(self):
        from katbridge import xrlayer

        with mock.patch.object(xrlayer, "XrLayerPad", return_value="xr") as cls:
            b = self.bridge("--backend", "openxr", "--heading", "on", "--xr-stick", "left")
            self.assertEqual(b._create_pad(), "xr")
            self.assertEqual(cls.call_args.kwargs["hand"], "left")
            self.assertEqual((b.args.heading, len(self.msgs)), ("off", 1))
            self.bridge("--backend", "openxr")._create_pad()
            self.assertEqual(len(self.msgs), 1)
            cls.side_effect = xrlayer.XrLayerError("busy")
            with self.assertRaises(runner.BridgeError):
                self.bridge("--backend", "openxr")._create_pad()

    def test_vjoy(self):
        from katbridge import vjoy

        with mock.patch.object(runner, "VJoyPad", return_value="vj") as cls:
            self.assertEqual(self.bridge("--backend", "vjoy", "--vjoy-sprint-button", "4")._create_pad(), "vj")
            self.assertEqual(cls.call_args.args[2], 4)
            self.assertTrue(cls.call_args.kwargs["turn_axis"])
            self.bridge("--backend", "vjoy", "--sprint", "none", "--yaw", "off")._create_pad()
            self.assertEqual(cls.call_args.args[2], 0)
            self.assertFalse(cls.call_args.kwargs["turn_axis"])
            cls.side_effect = vjoy.VJoyError("x")
            with self.assertRaises(runner.BridgeError):
                self.bridge("--backend", "vjoy")._create_pad()

    def test_vigem(self):
        with mock.patch.object(runner, "ViGEmPad", return_value="vg") as cls:
            self.assertEqual(self.bridge("--sprint", "a")._create_pad(), "vg")
            cls.assert_called_with("XUSB_GAMEPAD_A")
            for exc in (ImportError(), RuntimeError("no bus")):
                cls.side_effect = exc
                with self.assertRaises(runner.BridgeError):
                    self.bridge()._create_pad()

    def test_open_loads_sdk_and_warns(self):
        from katbridge import sdk as sdkmod

        b = runner.Bridge(parse(), say=self.msgs.append)
        with (
            mock.patch.object(sdkmod, "KatSdk", side_effect=sdkmod.KatSdkError("missing")),
            self.assertRaises(runner.BridgeError),
        ):
            b.open()
        b = runner.Bridge(parse(), say=self.msgs.append)
        with mock.patch.object(sdkmod, "KatSdk", return_value=FakeSdk()):
            b.open()
        self.assertEqual(self.msgs, [])  # ready at once: no warning
        with mock.patch.object(runner, "wait_for_gateway", return_value=False):
            b = runner.Bridge(parse(), sdk=FakeSdk(), say=self.msgs.append)
            b.open()
        self.assertEqual(len(self.msgs), 1)  # not ready: warning, keeps going
        self.assertIsInstance(b.pad, runner.DryPad)


class StepMoreTest(unittest.TestCase):
    def test_sideways_disconnected_and_heading_off(self):
        b = make("--smooth", "0", sdk=FakeSdk(walk(vx=2.5, yaw=90.0), walk(connected=False, vz=3.0)))
        st = b.step(0.01)
        self.assertGreater(st.x, 0.0)
        self.assertAlmostEqual(st.vx, 2.5)
        self.assertEqual(st.y, 0.0)  # heading off: no rotation by yaw 90
        st = b.step(0.01)
        self.assertEqual((st.x, st.y), (0.0, 0.0))

    def test_apply_keeps_heading_for_flat_and_resets_yaw(self):
        b = make("--heading", "on")
        b.step(0.01)
        self.assertTrue(b.apply(parse("--heading", "on")))
        self.assertEqual(b.args.heading, "on")
        self.assertIsNotNone(b.yaw._prev)  # same mode: state kept
        self.assertTrue(b.apply(parse("--heading", "on", "--yaw", "offset")))
        self.assertIsNone(b.yaw._prev)
        self.assertFalse(hasattr(b.pad, "invert_x"))

    def test_log_line(self):
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, "log.csv")
            s = walk(vx=0.5, vz=1.25, yaw=10.0, motion=4, lstatic=1)
            n = walk()
            n.extra = None
            b = make("--log", path, sdk=FakeSdk(s, n))
            b.step(0.01)
            b.step(0.01)
            b.close()
            rows = [r.split(";") for r in open(path, encoding="utf-8").read().splitlines()[1:]]
            self.assertLess(float(rows[0][0]), 5.0)
            self.assertGreaterEqual(float(rows[0][0]), 0.0)
            self.assertEqual(rows[0][1:10], ["1", "0.500", "1.250", "10.0", "4", "1", "0", "1", "0"])
            self.assertEqual(rows[0][15], "0")
            self.assertEqual(rows[1][5:10], ["-1"] * 5)
        finally:
            shutil.rmtree(d)

    def test_run_timing_and_close_zero(self):
        b = make("--rate", "50", sdk=FakeSdk(walk(vz=3.0)))
        dts = []
        step = b.step
        b.step = lambda dt: dts.append(dt) or step(dt)
        t0 = time.perf_counter()
        b.run(lambda: len(dts) >= 4)
        elapsed = time.perf_counter() - t0
        self.assertGreater(elapsed, 0.05)
        self.assertLess(elapsed, 0.5)
        self.assertTrue(all(0.0 <= dt < 0.2 for dt in dts))
        self.assertGreater(dts[-1], 0.01)
        pad = b.pad
        self.assertGreater(pad.y, 0.0)
        b.close()
        self.assertEqual((pad.x, pad.y, pad.sprint, pad.turn), (0.0, 0.0, False, 0.0))

    def test_worker_timing_and_restart_without_waiting(self):
        sdk = FakeSdk(walk(vz=2.0))
        w = runner.Worker(parse("--rate", "50"), say=lambda m: None, sdk=sdk)
        self.assertTrue(w.daemon)
        w.start()
        t0 = time.time()
        while w.state != "running" and time.time() - t0 < 3:
            time.sleep(0.01)
        polls = sdk.polls
        time.sleep(0.3)
        self.assertTrue(8 <= sdk.polls - polls <= 25, sdk.polls - polls)
        sdk.states = [walk(connected=False)]
        sdk.count = 0
        w.update(parse("--rate", "50", "--backend", "vjoy"))
        time.sleep(0.3)
        self.assertEqual(w.state, "running")  # restart does not wait for Gateway again
        w.stop()
        w.join(2.0)

    def test_worker_waits_on_first_start(self):
        msgs = []
        w = runner.Worker(parse(), say=msgs.append, sdk=FakeSdk(walk(connected=False), count=0))
        w.start()
        time.sleep(0.2)
        self.assertEqual(w.state, "starting")
        self.assertEqual(len(msgs), 1)  # "waiting for Gateway"
        w.stop()
        w.join(3.0)


if __name__ == "__main__":
    unittest.main()
