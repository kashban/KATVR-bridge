import ctypes
import math
import struct
import sys
import unittest

from katbridge.mapping import StickConfig, StickMapper
from katbridge.sdk import C2ExtraInfo, TreadMillData, parse_walk_data, yaw_deg
from katbridge.turn import HeadingComp, StopGate, YawConfig, YawMapper, is_standing, wrap_deg
from katbridge.vjoy import axis_value


def build_buffer(speed=(0.1, 0.0, 1.5), quat=(0, 0, 0, 1), connected=1, motion=4):
    extra = struct.pack("<4BI9f", 1, 0, 0, 1, motion, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    extra = extra.ljust(128, b"\0")
    name = b"KATWalkCoord2Plus".ljust(64, b"\0")
    dev = b"".join(struct.pack("<BBfB", 0, 0, 80.0 - i, 1) for i in range(3))
    return struct.pack("<64sBd4f3f", name, connected, 123.5, *quat, *speed) + dev + extra


class LayoutTest(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(ctypes.sizeof(TreadMillData), 250)
        self.assertEqual(ctypes.sizeof(C2ExtraInfo), 44)

    def test_parse(self):
        buf = build_buffer()
        self.assertEqual(len(buf), 250)
        s = parse_walk_data(TreadMillData.from_buffer_copy(buf))
        self.assertTrue(s.connected)
        self.assertEqual(s.name, "KATWalkCoord2Plus")
        self.assertAlmostEqual(s.speed[2], 1.5, places=5)
        self.assertAlmostEqual(s.speed[0], 0.1, places=5)
        self.assertEqual(s.battery, (80.0, 79.0, 78.0))
        self.assertEqual(s.motion, "move")
        self.assertEqual(s.extra.isLeftGround, 1)
        self.assertEqual(s.extra.isRightStatic, 1)

    def test_yaw(self):
        for deg in (0, 45, 90, -90, 170):
            h = math.radians(deg) / 2
            self.assertAlmostEqual(yaw_deg((0, math.sin(h), 0, math.cos(h))), deg, places=3)


class VJoyValueTest(unittest.TestCase):
    def test_axis_value(self):
        self.assertEqual(axis_value(-1.0), 0)
        self.assertEqual(axis_value(1.0), 32767)
        self.assertLessEqual(abs(axis_value(0.0) - 16384), 1)
        self.assertEqual(axis_value(5.0), 32767)  # clamped
        self.assertEqual(axis_value(1.0, invert=True), 0)  # Y forward = low value
        self.assertEqual(axis_value(-1.0, invert=True), 32767)
        self.assertEqual(axis_value(1.0, axis_max=32768), 32768)


class MappingTest(unittest.TestCase):
    def mk(self, **kw):
        return StickMapper(StickConfig(smooth_tau=0.0, **kw))

    def test_deadzone(self):
        m = self.mk()
        self.assertEqual(m.update(0.0, 0.1, 0.01), (0.0, 0.0, False))

    def test_forward_scaling(self):
        m = self.mk(vmax=2.5, deadzone=0.5)
        x, y, _ = m.update(0.0, 1.5, 0.01)
        self.assertAlmostEqual(y, 0.5)
        self.assertAlmostEqual(x, 0.0)
        _, y, _ = m.update(0.0, 10.0, 0.01)
        self.assertAlmostEqual(y, 1.0)

    def test_backward_and_strafe(self):
        m = self.mk(vmax=2.5, deadzone=0.5)
        x, y, _ = m.update(0.0, -1.5, 0.01)
        self.assertLess(y, 0)
        x, y, _ = m.update(1.5, 0.0, 0.01)
        self.assertGreater(x, 0)

    def test_sprint_hysteresis(self):
        m = self.mk(vmax=2.0, deadzone=0.0, sprint_on=0.85, sprint_off=0.7)
        self.assertFalse(m.update(0, 1.5, 0.01)[2])  # 0.75 < 0.85
        self.assertTrue(m.update(0, 1.8, 0.01)[2])  # 0.9 >= 0.85
        self.assertTrue(m.update(0, 1.5, 0.01)[2])  # 0.75 >= 0.7, stays
        self.assertFalse(m.update(0, 1.2, 0.01)[2])  # 0.6 < 0.7

    def test_smoothing_converges(self):
        m = StickMapper(StickConfig(vmax=2.0, deadzone=0.0, smooth_tau=0.1))
        y = 0.0
        for _ in range(200):
            _, y, _ = m.update(0, 2.0, 0.01)
        self.assertGreater(y, 0.99)
        self.assertLess(m.update(0, 2.0, 0.01)[1], 1.0001)

    def test_lateral_filter(self):
        m = self.mk(vmax=4.0, deadzone=0.0, lateral_deadzone=0.4, lateral_gain=0.5, lateral_ratio=0.0)
        self.assertEqual(m.update(0.3, 0.0, 0.01)[0], 0.0)  # below lateral dead zone
        x, _, _ = m.update(1.4, 0.0, 0.01)  # (1.4-0.4)*0.5 = 0.5 m/s -> 0.125
        self.assertAlmostEqual(x, 0.125, places=3)
        x, _, _ = m.update(-1.4, 0.0, 0.01)
        self.assertAlmostEqual(x, -0.125, places=3)

    def test_lateral_ratio_suppresses_step_spikes(self):
        m = self.mk(vmax=4.0, deadzone=0.3)
        x, y, _ = m.update(1.6, 2.0, 0.01)  # sideways spike while walking (from the probe log)
        self.assertEqual(x, 0.0)
        self.assertGreater(y, 0.3)
        x, _, _ = m.update(2.5, 1.0, 0.01)  # real side-stepping
        self.assertGreater(x, 0.0)

    def test_zero_deadzone_zero_input(self):
        m = self.mk(vmax=2.0, deadzone=0.0)
        self.assertEqual(m.update(0.0, 0.0, 0.01), (0.0, 0.0, False))

    def test_bad_config(self):
        with self.assertRaises(ValueError):
            StickMapper(StickConfig(vmax=0.1, deadzone=0.2))


class StopTest(unittest.TestCase):
    def test_stop_zeroes_quickly(self):
        m = StickMapper(StickConfig(smooth_tau=0.25, release_tau=0.06))
        for _ in range(200):
            m.update(0, 3.0, 0.01)
        self.assertGreater(m.update(0, 3.0, 0.01)[1], 0.5)
        y = 1.0
        for _ in range(50):  # 0.5 s standing
            _, y, _ = m.update(0, 3.0, 0.01, stop=True)
        self.assertLess(y, 0.01)

    def test_is_standing(self):
        self.assertTrue(is_standing(0, False, False))
        self.assertTrue(is_standing(4, True, True))
        self.assertFalse(is_standing(4, True, False))
        self.assertFalse(is_standing(0, True, True, "off"))
        self.assertFalse(is_standing(4, True, True, "motion"))

    def test_gate_debounce(self):
        g = StopGate(0.1)
        self.assertFalse(g.update(True, 0.05))
        self.assertFalse(g.update(False, 0.05))
        self.assertFalse(g.update(True, 0.05))
        self.assertTrue(g.update(True, 0.06))


class YawTest(unittest.TestCase):
    def test_wrap(self):
        self.assertAlmostEqual(wrap_deg(350 - (-170)), 160.0)
        self.assertAlmostEqual(wrap_deg(-170 - 170), 20.0)

    def test_rate_turn_and_wrap(self):
        y = YawMapper(YawConfig(smooth_tau=0.0, rate_max=100.0, rate_deadzone=0.0))
        self.assertEqual(y.update(170.0, 0.01), 0.0)
        out = y.update(-179.0, 0.01)  # +11 degrees across the 180-degree seam -> right
        self.assertEqual(out, 1.0)
        self.assertEqual(y.update(-179.0, 0.01), 0.0)

    def test_rate_deadzone_and_invert(self):
        y = YawMapper(YawConfig(smooth_tau=0.0, rate_deadzone=5.0, invert=True))
        y.update(0.0, 0.01)
        self.assertEqual(y.update(0.01, 0.01), 0.0)  # 1 deg/s
        self.assertLess(y.update(1.0, 0.01), 0.0)

    def test_offset_mode(self):
        y = YawMapper(YawConfig(mode="offset", offset_range=60.0, offset_deadzone=10.0, smooth_tau=0.0))
        y.update(0.0, 0.01)
        self.assertEqual(y.update(5.0, 0.01), 0.0)
        self.assertAlmostEqual(y.update(35.0, 0.01), 0.5)
        self.assertEqual(y.update(90.0, 0.01), 1.0)
        self.assertLess(y.update(-40.0, 0.01), 0.0)


class HeadingTest(unittest.TestCase):
    def test_rotation(self):
        h = HeadingComp()
        self.assertEqual(h.apply(0.0, 1.0, 10.0), (0.0, 1.0))  # sets the reference
        x, y = h.apply(0.0, 1.0, 100.0)  # turned 90 degrees right
        self.assertAlmostEqual(x, 1.0)
        self.assertAlmostEqual(y, 0.0)
        x, y = h.apply(0.0, 1.0, -170.0)  # 180 degrees (seam): backward
        self.assertAlmostEqual(abs(y), 1.0)
        self.assertLess(y, 0)

    def test_recenter_and_invert(self):
        h = HeadingComp(invert=True)
        h.apply(0, 1, 0.0)
        x, _ = h.apply(0.0, 1.0, 90.0)
        self.assertAlmostEqual(x, -1.0)
        h.recenter(90.0)
        self.assertAlmostEqual(h.apply(0.0, 1.0, 90.0)[1], 1.0)


class VrDefaultsTest(unittest.TestCase):
    def test_vr_defaults_start_faster(self):
        import bridge

        v = bridge.VR_STICK_DEFAULTS
        sc = StickMapper(StickConfig(smooth_tau=0.25))
        vr = StickMapper(StickConfig(vmax=v["vmax"], deadzone=v["deadzone"], expo=v["expo"], smooth_tau=v["smooth"]))
        # first step: 1.2 m/s for 0.3 s
        for _ in range(30):
            ys = sc.update(0.0, 1.2, 0.01)[1]
            yv = vr.update(0.0, 1.2, 0.01)[1]
        self.assertLess(ys, 0.2)
        self.assertGreater(yv, 0.45)


class XrLayerTest(unittest.TestCase):
    def test_layout_matches_kat_shm_h(self):
        from katbridge import xrlayer

        self.assertEqual(xrlayer.LAYOUT.size, 80)
        buf = xrlayer.pack_state(
            4, True, 123456789, 0.5, -0.25, 91.5, 20.0, 1, 0, 3, -1, debug=True, rel_deadband=6.0, rel_tau=0.3
        )
        self.assertEqual(struct.unpack_from("<I", buf, 0)[0], 0x5854414B)
        self.assertEqual(struct.unpack_from("<I", buf, xrlayer.SEQ_OFFSET)[0], 4)
        self.assertEqual(struct.unpack_from("<Q", buf, 16)[0], 123456789)  # offsetof(tick_ms)
        self.assertEqual(struct.unpack_from("<ff", buf, 24), (0.5, -0.25))
        self.assertEqual(struct.unpack_from("<i", buf, 52)[0], -1)  # offsetof(yaw_sign)
        self.assertEqual(struct.unpack_from("<I", buf, 56)[0], 1)  # offsetof(debug)
        self.assertAlmostEqual(struct.unpack_from("<f", buf, 64)[0], 0.3, places=5)  # offsetof(rel_tau)

    @unittest.skipUnless(sys.platform == "win32", "shared memory is Windows only")
    def test_shared_memory_roundtrip(self):
        import mmap

        from katbridge import xrlayer

        k32 = ctypes.WinDLL("kernel32")
        k32.OpenMutexW.restype = ctypes.c_void_p
        other = k32.OpenMutexW(0x00100000, False, xrlayer.WRITER_MUTEX)  # SYNCHRONIZE
        if other:
            k32.CloseHandle(ctypes.c_void_p(other))
            self.skipTest("bridge.py --backend openxr is running")
        pad = xrlayer.XrLayerPad(heading="head", hand="right", trim=0.0, yaw_sign="inverted", output="space", speed=2.0)
        try:
            pad.set_body(45.0, True)
            pad.set(0.3, 0.8, False)
            pad.recenter()
            pad.update()
            reader = mmap.mmap(-1, xrlayer.LAYOUT.size, tagname=xrlayer.SHM_NAME)
            v = xrlayer.LAYOUT.unpack(reader[: xrlayer.LAYOUT.size])
            reader.close()
            (
                magic,
                version,
                seq,
                connected,
                tick,
                x,
                y,
                yaw,
                tau,
                heading,
                hand,
                recenter,
                sign,
                debug,
                db,
                rtau,
                flags,
                output,
                speed,
            ) = v
            self.assertEqual((flags, output), (xrlayer.FLAG_TOUCH | xrlayer.FLAG_GESTURE, 1))
            self.assertAlmostEqual(speed, 2.0, places=5)
            self.assertEqual(
                (magic, version, connected, heading, hand, recenter, sign, debug), (0x5854414B, 5, 1, 0, 1, 1, -1, 0)
            )
            self.assertAlmostEqual(db, 6.0, places=5)
            with self.assertRaises(xrlayer.XrLayerError):  # a second bridge must not write
                xrlayer.XrLayerPad()
            self.assertEqual(seq % 2, 0)
            self.assertAlmostEqual(x, 0.3, places=5)
            self.assertAlmostEqual(yaw, 45.0, places=5)
            self.assertLess(abs(xrlayer.tick_ms() - tick), 1000)
        finally:
            pad.close()
        xrlayer.XrLayerPad().close()  # after close() the lock is free again


class I18nTest(unittest.TestCase):
    def test_all_messages_translated(self):
        from tools.check_i18n import LANGS, used_strings

        used = used_strings()
        self.assertGreater(len(used), 50)
        for lang, table in LANGS.items():
            self.assertEqual(sorted(set(used) - set(table)), [], lang)

    def test_placeholders_match(self):
        import string

        from katbridge.i18n import LANGS

        def fields(t):
            return sorted(f for _, f, _, _ in string.Formatter().parse(t) if f is not None)

        for lang, table in LANGS.items():
            for en, tr in table.items():
                self.assertEqual(fields(en), fields(tr), f"{lang}: {en!r}")


if __name__ == "__main__":
    unittest.main()
