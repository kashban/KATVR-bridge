"""Tests of the walking statistics: counting (katbridge.stats), the bridge, the console and the desktop app."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import bridge
from katbridge import config, runner, stats
from tests.test_app import FakeSdk, parse


def state(vx=0.0, vz=0.0, left=1, right=1, connected=True, extra=True):
    feet = SimpleNamespace(isLeftGround=left, isRightGround=right, motionType=4, isLeftStatic=0, isRightStatic=0)
    return SimpleNamespace(
        connected=connected, name="KATWalkC2", speed=(vx, 0.0, vz), yaw=0.0, extra=feet if extra else None
    )


def feed(session, *polls, dt=0.1, standing=False):
    for p in polls:
        session.update(p, standing, dt)
    return session


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, "sub", "sessions.jsonl")
        env = mock.patch.dict(os.environ, {"KATBRIDGE_CONFIG": os.path.join(self.dir, "config.json")})
        env.start()
        self.addCleanup(env.stop)


class CountTest(unittest.TestCase):
    def test_distance_and_time(self):
        s = feed(stats.Session("x", scale=0.5), *[state(vx=3.0, vz=4.0)] * 10)
        self.assertAlmostEqual(s.distance_m, 2.5)  # 5 m/s * 0.5 * 1 s
        self.assertAlmostEqual(s.walk_s, 1.0)
        self.assertAlmostEqual(s.duration_s, 1.0)
        self.assertEqual(s.steps, 0)

    def test_not_walking(self):
        s = stats.Session("x")
        feed(s, state(vz=0.09), state(vz=2.0, connected=False), state(vz=float("nan")))
        feed(s, state(vz=2.0), standing=True)
        self.assertEqual((s.distance_m, s.walk_s, s.kcal), (0.0, 0.0, 0.0))
        self.assertAlmostEqual(s.duration_s, 0.4)

    def test_long_gap_is_limited(self):
        s = feed(stats.Session("x"), state(vz=1.0), dt=3600.0)
        self.assertAlmostEqual(s.distance_m, 0.5)
        feed(s, state(vz=1.0), dt=-1.0)
        self.assertAlmostEqual(s.duration_s, 0.5)

    def test_steps_both_feet(self):
        down, left, right = state(vz=1.0), state(vz=1.0, left=0), state(vz=1.0, right=0)
        s = feed(stats.Session("x"), down, left, left, down, right, right, down, left, down)
        self.assertEqual(s.steps, 3)

    def test_contact_flicker_is_no_step(self):
        s = feed(stats.Session("x"), state(vz=1.0, left=0), state(vz=1.0), dt=0.015)
        self.assertEqual(s.steps, 0)
        feed(s, *[state(vz=1.0, left=0)] * 4, state(vz=1.0), dt=0.015)  # 60 ms in the air
        self.assertEqual(s.steps, 1)

    def test_lifting_a_foot_while_standing_is_no_step(self):
        s = feed(stats.Session("x"), state(left=0), state(left=0), state())
        self.assertEqual(s.steps, 0)
        feed(s, state(vz=1.0), state(left=0), state(left=0), state())  # the last step before stopping counts
        self.assertEqual(s.steps, 1)
        feed(s, *[state(left=0)] * 6, state())
        self.assertEqual(s.steps, 1)

    def test_without_foot_data(self):
        s = feed(stats.Session("x"), state(vz=1.0, extra=False))
        self.assertEqual(s.steps, 0)
        self.assertAlmostEqual(s.distance_m, 0.1)

    def test_kcal(self):
        # 1.5 m/s = 90 m/min: 12.5 ml/(kg min) * 80 kg = 1 l/min = 5 kcal/min
        self.assertAlmostEqual(stats.kcal_per_second(1.5, 80.0) * 60, 5.0)
        # 2.5 m/s = 150 m/min, running: 33.5 ml/(kg min) * 80 kg = 2.68 l/min
        self.assertAlmostEqual(stats.kcal_per_second(2.5, 80.0) * 60, 13.4)
        self.assertGreater(stats.kcal_per_second(2.2, 80.0), 1.5 * stats.kcal_per_second(2.19, 80.0))
        s = feed(stats.Session("x", weight=80.0, scale=0.5), *[state(vz=3.0)] * 10)
        self.assertAlmostEqual(s.kcal * 60, 5.0)  # from the corrected speed

    def test_format(self):
        self.assertEqual(stats.fmt_time(3725.9), "1:02:05")
        self.assertEqual((stats.fmt_distance(999.4), stats.fmt_distance(1000)), ("999 m", "1.00 km"))


class StoreTest(TempDirTest):
    def session(self, name="Game", **kw):
        return feed(stats.Session(name, path=self.path, **kw), *[state(vz=4.0)] * 10)

    def test_last_line_of_a_session_counts(self):
        s = self.session()
        s.save()
        feed(s, *[state(vz=4.0)] * 10)
        s.save()
        self.session("Ünreal").save()
        records = stats.load(self.path)
        self.assertEqual([(r["name"], r["distance_m"]) for r in records], [("Game", 8.0), ("Ünreal", 4.0)])
        self.assertEqual(records[0]["start"], s.start)

    def test_nothing_to_store(self):
        stats.Session("x", path=self.path).save()
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(stats.load(self.path), [])
        feed(stats.Session("x"), state(vz=5.0), state(vz=5.0), state(vz=5.0)).save()  # path=None

    def test_broken_lines(self):
        self.session().save()
        with open(self.path, "a", encoding="utf-8") as f:
            f.write('{"id": "cut o\n[1]\n{"id": "a", "name": "no counters"}\n')
        self.assertEqual(len(stats.load(self.path)), 1)

    def test_save_if_due(self):
        s = self.session()
        s.save_if_due()
        self.assertFalse(os.path.exists(self.path))
        now = time.monotonic()
        with mock.patch.object(stats.time, "monotonic", lambda: now + stats.SAVE_INTERVAL + 1):
            s.save_if_due()
            s.save_if_due()  # not again at once
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(len(f.readlines()), 1)

    def test_totals(self):
        for name in ("b", "A", "b"):
            self.session(name).save()
        t = stats.totals(stats.load(self.path))
        self.assertEqual(list(t), ["A", "b"])
        self.assertEqual((t["b"]["sessions"], t["b"]["distance_m"]), (2, 8.0))

    def test_config(self):
        self.assertEqual(stats.sessions_path(), os.path.join(self.dir, "sessions.jsonl"))
        with open(config.config_path(), "w", encoding="utf-8") as f:
            json.dump({"profiles": {"P": {}}, "weight": "heavy", "distance_scale": -1}, f)
        data = config.load()
        self.assertEqual((data["weight"], data["distance_scale"]), (config.DEFAULT_WEIGHT, 1.0))
        self.assertEqual([config.positive(v, 7.0) for v in (3, 0, True, None, float("inf"))], [3.0, 7.0, 7.0, 7.0, 7.0])


class BridgeStatsTest(TempDirTest):
    def test_bridge_counts_and_stores_on_close(self):
        s = stats.Session("Game", path=self.path)
        b = runner.Bridge(parse(), sdk=FakeSdk(state(vz=4.0)), say=lambda m: None, session=s)
        b.open(wait=False)
        for _i in range(10):
            b.step(0.1)
        b.close()
        self.assertEqual(stats.load(self.path)[0]["distance_m"], 4.0)

    def test_write_error_does_not_stop_the_walking(self):
        msgs = []
        s = stats.Session("Game", path=self.path)
        s.save_if_due = s.save = mock.Mock(side_effect=OSError("disk full"))
        b = runner.Bridge(parse(), sdk=FakeSdk(state(vz=4.0)), say=msgs.append, session=s)
        b.open(wait=False)
        self.assertTrue(b.step(0.1).connected)
        b.close()
        self.assertIn("disk full", msgs[-1])

    def test_worker_changes_the_session(self):
        first, second = stats.Session("A", path=self.path), stats.Session("B", path=self.path)
        w = runner.Worker(parse(), say=lambda m: None, sdk=FakeSdk(state(vz=100.0)), session=first)
        w.start()
        self.wait(lambda: first.distance_m > 2)
        w.session = second
        self.wait(lambda: second.distance_m > 2)
        w.stop()
        w.join(2.0)
        records = stats.load(self.path)
        self.assertEqual([r["name"] for r in records], ["A", "B"])
        self.assertEqual(records[0], first.record())  # nothing was added after the change

    def wait(self, cond):
        end = time.time() + 3
        while not cond():
            self.assertLess(time.time(), end, "timeout")
            time.sleep(0.01)


class ConsoleTest(TempDirTest):
    def args(self, *argv):
        return bridge.build_parser().parse_args(argv)

    def output(self):
        out = io.StringIO()
        with mock.patch("sys.argv", ["bridge.py", "--show-stats"]), contextlib.redirect_stdout(out):
            bridge.main()
        return out.getvalue()

    def test_new_session(self):
        config.save({**config.empty(), "weight": 90.0, "distance_scale": 0.7})
        s = bridge.new_session(self.args("--stats-name", "Demo401"))
        self.assertEqual((s.name, s.weight, s.scale, s.path), ("Demo401", 90.0, 0.7, stats.sessions_path()))
        s = bridge.new_session(self.args("--weight", "60", "--distance-scale", "0.5", "--no-stats"))
        self.assertEqual((s.name, s.weight, s.scale, s.path), ("Default", 60.0, 0.5, None))
        self.assertIsNone(bridge.new_session(self.args("--dry-run")).path)

    def test_main_stores_and_prints_the_session(self):
        def run(b, _stop, _show):
            for _i in range(10):
                b.step(0.1)
            raise KeyboardInterrupt

        out = io.StringIO()
        with (
            mock.patch("sys.argv", ["bridge.py", "--stats-name", "Demo401"]),
            mock.patch.object(runner.Bridge, "run", run),
            mock.patch.object(runner.Bridge, "_create_pad", lambda b: runner.DryPad()),
            mock.patch.object(runner, "wait_for_gateway", lambda *a, **k: True),
            mock.patch("katbridge.sdk.KatSdk", lambda dll: FakeSdk(state(vz=4.0))),
            contextlib.redirect_stdout(out),
        ):
            bridge.main()
        self.assertIn("4 m", out.getvalue().splitlines()[-1])
        self.assertEqual([r["name"] for r in stats.load()], ["Demo401"])

    def test_show_stats(self):
        self.assertNotIn("Demo401", self.output())
        feed(stats.Session("Demo401", path=stats.sessions_path()), *[state(vz=4.0)] * 10).save()
        self.assertIn("Demo401", self.output())
        self.assertIn("4 m", self.output())


class GuiStatsTest(TempDirTest):
    def setUp(self):
        super().setUp()
        import tkinter as tk

        import gui

        self.root = tk.Tk()
        self.root.withdraw()
        self.app = gui.App(self.root, stats_path=self.path)
        self.addCleanup(self.app.quit)

    def run_fake_worker(self):
        a = self.app
        a.worker = mock.Mock(state="running", status=runner.Status())
        a.worker.is_alive.return_value = True
        a.worker.session = a.new_session(a.collect())
        return a.worker

    def rows(self):
        self.app.show_totals()
        return [self.app.totals.item(i, "values") for i in self.app.totals.get_children()]

    def test_totals_and_running_session(self):
        self.assertEqual(self.rows(), [])
        feed(stats.Session("Demo401", path=self.path), *[state(vz=4.0)] * 10).save()
        w = self.run_fake_worker()
        feed(w.session, *[state(vz=4.0)] * 20)
        self.assertEqual([(r[0], r[1], r[4]) for r in self.rows()], [("Default", "1", "8 m"), ("Demo401", "1", "4 m")])
        self.app._poll()
        self.assertEqual(self.app.session_lbls["distance"].cget("text"), "8 m")

    def test_weight_and_scale(self):
        a, w = self.app, self.run_fake_worker()
        a.person_vars["weight"].set(82.0)
        a.person_vars["distance_scale"].set(0.6)
        self.assertEqual((w.session.weight, w.session.scale), (82.0, 0.6))
        a.person_vars["weight"].set("8x")  # half-typed
        saved = config.load()
        self.assertEqual((saved["weight"], saved["distance_scale"]), (82.0, 0.6))

    def test_profile_or_dry_run_begins_a_new_session(self):
        a, w = self.app, self.run_fake_worker()
        first = w.session
        a.vars["vmax"].set(3.0)
        a.apply()
        self.assertIs(w.session, first)
        a.data["profiles"]["Demo401"] = {}
        a.load_profile("Demo401")
        a.apply()
        self.assertEqual((w.session.name, w.session.path), ("Demo401", self.path))
        a.vars["dry_run"].set(True)
        a.apply()
        self.assertIsNone(w.session.path)
        second = w.session
        a.apply()
        self.assertIs(w.session, second)
