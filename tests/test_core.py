"""Edge cases found by mutation testing (tools/mutate.py): boundaries, smoothing, defaults, hardware wrappers
against fake DLLs."""

import ast
import collections
import ctypes
import math
import os
import sys
import tempfile
import unittest
from unittest import mock

from katbridge import i18n, mapping, sdk, vjoy, xrlayer
from katbridge.mapping import StickConfig, StickMapper
from katbridge.turn import HeadingComp, StopGate, YawConfig, YawMapper, is_standing
from tests.test_kat import build_buffer


class StickEdgeTest(unittest.TestCase):
    def test_documented_defaults(self):
        c = StickConfig()
        self.assertEqual((c.vmax, c.deadzone, c.expo, c.smooth_tau, c.release_tau), (4.0, 0.3, 1.0, 0.0, 0.06))
        self.assertEqual((c.sprint_on, c.sprint_off), (0.90, 0.75))
        self.assertEqual((c.lateral_deadzone, c.lateral_ratio, c.lateral_gain), (0.4, 1.0, 2.0))

    def test_clamp(self):
        self.assertEqual(mapping.clamp(-2.0, -1.0, 1.0), -1.0)
        self.assertEqual(mapping.clamp(2.0, -1.0, 1.0), 1.0)
        self.assertEqual(mapping.clamp(0.5, -1.0, 1.0), 0.5)

    def test_vmax_equal_deadzone_rejected(self):
        with self.assertRaises(ValueError):
            StickMapper(StickConfig(vmax=0.3, deadzone=0.3))
        m = StickMapper(StickConfig())
        with self.assertRaises(ValueError):
            m.set_config(StickConfig(vmax=0.3, deadzone=0.3))
        self.assertEqual(m.cfg.vmax, 4.0)

    def test_lateral_ratio_boundary_counts(self):
        m = StickMapper(StickConfig(vmax=4.0, deadzone=0.0, lateral_ratio=1.0, lateral_deadzone=0.4, lateral_gain=1.0))
        x, _, _ = m.update(1.0, 1.0, 0.01)  # |x| == ratio * |z|: still sideways movement
        self.assertGreater(x, 0.0)

    def test_expo(self):
        m = StickMapper(StickConfig(vmax=2.0, deadzone=0.0, expo=2.0))
        self.assertAlmostEqual(m.update(0.0, 1.0, 0.01)[1], 0.25)

    def test_rise_uses_smooth_tau(self):
        m = StickMapper(StickConfig(vmax=2.0, deadzone=0.0, smooth_tau=0.25, release_tau=0.06))
        y = 0.0
        for _ in range(10):
            _, y, _ = m.update(0.0, 2.0, 0.01)
        self.assertAlmostEqual(y, 1.0 - math.exp(-0.4), places=4)

    def test_slowing_down_uses_release_tau(self):
        def run(**kw):
            m = StickMapper(StickConfig(vmax=2.0, deadzone=0.0, **kw))
            m._y = 1.0
            y = 1.0
            for _ in range(10):
                _, y, _ = m.update(0.0, 1.0, 0.01)
            return y

        self.assertAlmostEqual(run(smooth_tau=0.25, release_tau=0.06), 0.5 + 0.5 * math.exp(-0.1 / 0.06), places=4)
        self.assertAlmostEqual(run(smooth_tau=0.25, release_tau=0.0), 0.5 + 0.5 * math.exp(-0.4), places=4)
        self.assertAlmostEqual(run(smooth_tau=0.5, release_tau=0.8), 0.5 + 0.5 * math.exp(-0.2), places=4)

    def test_zero_dt_jumps_to_target(self):
        m = StickMapper(StickConfig(vmax=2.0, deadzone=0.0, smooth_tau=0.25))
        self.assertAlmostEqual(m.update(0.0, 1.0, 0.0)[1], 0.5)

    def test_sprint_exact_thresholds(self):
        m = StickMapper(StickConfig(vmax=2.0, deadzone=0.0, sprint_on=0.9, sprint_off=0.7))
        self.assertTrue(m.update(0.0, 1.8, 0.01)[2])  # exactly sprint_on
        self.assertTrue(m.update(0.0, 1.4, 0.01)[2])  # exactly sprint_off: still sprinting

    def test_reset_and_set_config_keep_or_clear_state(self):
        m = StickMapper(StickConfig(vmax=2.0, deadzone=0.0, smooth_tau=0.1))
        for _ in range(100):
            m.update(0.0, 2.0, 0.01)
        m.set_config(StickConfig(vmax=4.0, deadzone=0.0, smooth_tau=0.1))
        self.assertGreater(m._y, 0.99)  # position kept
        self.assertTrue(m._sprint)
        m.reset()
        self.assertEqual((m._x, m._y, m._sprint), (0.0, 0.0, False))
        _, y, _ = m.update(0.0, 4.0, 0.01)
        self.assertAlmostEqual(y, 1.0 - math.exp(-0.1))  # rises from 0 again


class TurnEdgeTest(unittest.TestCase):
    def test_documented_defaults(self):
        c = YawConfig()
        self.assertEqual(
            (c.mode, c.rate_max, c.rate_deadzone, c.offset_range, c.offset_deadzone, c.gain, c.smooth_tau),
            ("rate", 180.0, 4.0, 60.0, 8.0, 1.0, 0.05),
        )
        self.assertEqual(StopGate().hold_s, 0.12)

    def test_rate_smoothing_value_and_reset(self):
        y = YawMapper(YawConfig())
        expected = (100.0 * (1 - math.exp(-0.2)) - 4.0) / 176.0
        for _ in range(2):
            y.update(0.0, 0.01)
            self.assertAlmostEqual(y.update(1.0, 0.01), expected, places=5)
            y.reset()

    def test_off_and_zero_dt(self):
        self.assertEqual(YawMapper(YawConfig(mode="off")).update(50.0, 0.01), 0.0)
        y = YawMapper(YawConfig(smooth_tau=0.0, rate_deadzone=0.0))
        y.update(0.0, 0.01)
        out = y.update(1.0, 0.01)
        self.assertGreater(out, 0.0)
        self.assertEqual(y.update(5.0, 0.0), out)
        self.assertEqual(y.update(9.0, -0.01), out)

    def test_offset_relative_to_reference(self):
        y = YawMapper(YawConfig(mode="offset", offset_range=60.0, offset_deadzone=10.0, smooth_tau=0.0))
        y.update(100.0, 0.01)
        self.assertAlmostEqual(y.update(135.0, 0.01), 0.5)
        y.update(150.0, 0.01)
        y.recenter()
        self.assertEqual(y.update(150.0, 0.01), 0.0)

    def test_gain(self):
        y = YawMapper(YawConfig(mode="offset", offset_range=60.0, offset_deadzone=10.0, smooth_tau=0.0, gain=0.5))
        y.update(0.0, 0.01)
        self.assertAlmostEqual(y.update(35.0, 0.01), 0.25)
        y.cfg.gain = 3.0
        self.assertEqual(y.update(35.0, 0.01), 1.0)

    def test_feet_mode(self):
        self.assertTrue(is_standing(4, True, True, "feet"))
        self.assertFalse(is_standing(0, False, True, "feet"))
        self.assertTrue(is_standing(0, False, False, "motion"))

    def test_gate_exact_and_reset(self):
        g = StopGate(0.12)
        self.assertTrue(g.update(True, 0.12))
        g.reset()
        self.assertFalse(g.update(True, 0.05))

    def test_heading_rel_cleared(self):
        h = HeadingComp()
        self.assertEqual(h.rel, 0.0)
        h.apply(0.0, 1.0, 0.0)
        h.apply(0.0, 1.0, 40.0)
        self.assertEqual(h.rel, 40.0)
        h.recenter(40.0)
        self.assertEqual(h.rel, 0.0)
        h.apply(0.0, 1.0, 80.0)
        h.reset()
        self.assertEqual((h.rel, h.ref), (0.0, None))

    def test_heading_rotates_sideways_input(self):
        h = HeadingComp()
        h.apply(0.0, 0.0, 0.0)
        x, y = h.apply(1.0, 1.0, 30.0)
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        self.assertAlmostEqual(x, c + s)
        self.assertAlmostEqual(y, c - s)


class FakeMmap(bytearray):
    def close(self):
        pass


class XrLayerEdgeTest(unittest.TestCase):
    def pad(self):
        p = xrlayer.XrLayerPad.__new__(xrlayer.XrLayerPad)
        p.configure()
        p._mm = FakeMmap(xrlayer.LAYOUT.size)
        p._seq = 0
        p._recenter = 0
        p.last_tick = 0
        p.x = p.y = p.yaw = 0.0
        p.connected = False
        return p

    def test_configure(self):
        p = self.pad()
        p.configure("head", "left", 5.0, "auto", True, 3.0, 0.1, False, "space", 2.0, True)
        self.assertEqual(
            (p._heading, p._hand, p._trim, p._sign, p._debug, p._deadband, p._smooth), (0, 0, 5.0, 0, True, 3.0, 0.1)
        )
        self.assertEqual((p._flags, p._output, p._speed), (xrlayer.FLAG_GESTURE, 1, 2.0))
        p.configure(touch=True, gesture=False)
        self.assertEqual((p._flags, p._hand, p._heading, p._sign), (xrlayer.FLAG_TOUCH, 0, 1, 1))

    def test_update_seqlock_and_wrap(self):
        p = self.pad()
        p._seq = 0xFFFFFFFE
        p._recenter = 0xFFFFFFFF
        p.recenter()
        p.set(0.5, -0.5, True, 0.7)
        p.set_body(12.0, True)
        p.update()
        v = xrlayer.LAYOUT.unpack(bytes(p._mm))
        self.assertEqual(v[2], 0)  # seq wrapped to an even value
        self.assertEqual(p._seq, 0)
        self.assertEqual(v[11], 0)  # recenter counter wrapped
        self.assertEqual((v[3], v[5], v[6], v[7]), (1, 0.5, -0.5, 12.0))
        p.update()
        self.assertEqual(xrlayer.LAYOUT.unpack(bytes(p._mm))[2], 2)

    def test_close_sends_zero(self):
        p = self.pad()
        p._lock = None
        p.set(0.5, 0.5, False)
        p.connected = True
        with mock.patch("ctypes.windll", create=True):
            p.close()
        v = xrlayer.LAYOUT.unpack(bytes(p._mm))
        self.assertEqual((v[3], v[5], v[6]), (0, 0.0, 0.0))

    def test_tick_ms_fallback(self):
        with (
            mock.patch.object(xrlayer.sys, "platform", "linux"),
            mock.patch.object(xrlayer.time, "monotonic", return_value=12.3456),
        ):
            self.assertEqual(xrlayer.tick_ms(), 12345)
            with self.assertRaises(xrlayer.XrLayerError):
                xrlayer.XrLayerPad()

    def test_pack_defaults(self):
        v = xrlayer.LAYOUT.unpack(xrlayer.pack_state(1, 0, 2, 0.0, 0.0, 0.0, 0.0, 1, 1, 0, 1))
        self.assertEqual((v[0], v[1], v[3], v[13], v[14], v[16], v[17]), (xrlayer.MAGIC, 5, 0, 0, 0.0, 0, 0))
        self.assertEqual((xrlayer.FLAG_TOUCH, xrlayer.FLAG_GESTURE, xrlayer.SEQ_OFFSET), (1, 2, 8))
        self.assertEqual(xrlayer.HAND, {"left": 0, "right": 1})
        self.assertEqual(xrlayer.YAW_SIGN, {"auto": 0, "normal": 1, "inverted": -1})


class FakeFn:
    """ctypes-like function: accepts restype/argtypes, records calls."""

    def __init__(self, result=1, log=None, name=""):
        self.result, self.log, self.name = result, log, name

    def __call__(self, *a):
        if self.log is not None:
            self.log.append((self.name, a))
        return self.result(*a) if callable(self.result) else self.result


class FakeVJoyDll:
    def __init__(
        self, enabled=1, status=vjoy.VJD_STAT_FREE, acquire=1, axes=(0x30, 0x31, 0x33), axis_max=1000, buttons=8
    ):
        self.calls = []

        def axis_max_fn(dev, usage, ref):
            ref._obj.value = axis_max
            return 1

        fns = dict(
            vJoyEnabled=enabled,
            GetVJDStatus=status,
            AcquireVJD=acquire,
            RelinquishVJD=None,
            SetAxis=1,
            SetBtn=1,
            ResetVJD=1,
            GetVJDAxisExist=lambda dev, usage: int(usage in axes),
            GetVJDAxisMax=axis_max_fn,
            GetVJDButtonNumber=buttons,
        )
        for name, r in fns.items():
            setattr(self, name, FakeFn(r, self.calls, name))

    def called(self, name):
        return [a for n, a in self.calls if n == name]


class VJoyEdgeTest(unittest.TestCase):
    def setUp(self):
        fd, self.dll = tempfile.mkstemp(suffix=".dll")
        os.close(fd)

    def tearDown(self):
        os.remove(self.dll)

    def device(self, fake, **kw):
        with (
            mock.patch.object(vjoy.ctypes, "CDLL", return_value=fake),
            mock.patch.object(vjoy.os, "add_dll_directory", create=True),
            mock.patch.object(vjoy.sys, "platform", "win32"),
        ):
            return vjoy.VJoyDevice(2, self.dll, **kw)

    def test_axis_clamp_and_ids(self):
        self.assertEqual(vjoy.axis_value(-5.0), 0)
        self.assertEqual(vjoy.axis_value(0.5, axis_max=1000), 750)
        self.assertEqual((vjoy.HID_USAGE_X, vjoy.HID_USAGE_Y, vjoy.HID_USAGE_RX), (0x30, 0x31, 0x33))

    def test_find_dll(self):
        self.assertEqual(vjoy.find_dll(self.dll), self.dll)
        with mock.patch.dict(os.environ, {"VJOY_DLL": self.dll}):
            self.assertEqual(vjoy.find_dll(None), self.dll)
        with mock.patch.dict(os.environ, {"VJOY_DLL": ""}), mock.patch.object(vjoy, "DLL_CANDIDATES", []):
            with self.assertRaises(vjoy.VJoyError):
                vjoy.find_dll(os.path.join(tempfile.gettempdir(), "missing.dll"))

    def test_device(self):
        fake = FakeVJoyDll()
        d = self.device(fake, turn_axis=True)
        self.assertEqual((d.axis_max, d.buttons, d.id), (1000, 8, 2))
        self.assertIn((2,), fake.called("ResetVJD"))
        fake.calls.clear()
        d.set_axes(1.0, 1.0)
        self.assertEqual(fake.called("SetAxis"), [(1000, 2, 0x30), (0, 2, 0x31)])  # forward = low Y
        fake.calls.clear()
        d.set_axes(-1.0, 1.0, invert_y=True, invert_x=True)
        self.assertEqual(fake.called("SetAxis"), [(1000, 2, 0x30), (1000, 2, 0x31)])
        fake.calls.clear()
        d.set_turn(-1.0)
        d.set_button(3, True)
        d.set_button(3, False)
        self.assertEqual(fake.called("SetAxis"), [(0, 2, 0x33)])
        self.assertEqual(fake.called("SetBtn"), [(1, 2, 3), (0, 2, 3)])
        d.close()
        self.assertEqual(fake.called("RelinquishVJD"), [(2,)])

    def test_device_without_turn_axis(self):
        fake = FakeVJoyDll(axes=(0x30, 0x31), axis_max=0)
        d = self.device(fake)
        self.assertEqual(d.axis_max, 32767)
        fake.calls.clear()
        d.set_turn(1.0)
        self.assertEqual(fake.called("SetAxis"), [])

    def test_device_errors(self):
        cases = [
            (dict(enabled=0), "vJoy"),
            (dict(status=vjoy.VJD_STAT_BUSY), i18n._("in use by another program")),
            (dict(status=vjoy.VJD_STAT_MISS), i18n._("not configured (Configure vJoy)")),
            (dict(status=vjoy.VJD_STAT_UNKN), i18n._("unknown")),
            (dict(acquire=0), "2"),
            (dict(axes=(0x30,)), "Y"),
        ]
        for kw, text in cases:
            fake = FakeVJoyDll(**kw)
            with self.assertRaises(vjoy.VJoyError) as cm:
                self.device(fake)
            self.assertIn(text, str(cm.exception), kw)
        fake = FakeVJoyDll(axes=(0x30, 0x31))
        with self.assertRaises(vjoy.VJoyError):
            self.device(fake, turn_axis=True)
        self.assertEqual(fake.called("RelinquishVJD"), [(2,)])
        self.device(FakeVJoyDll(status=vjoy.VJD_STAT_OWN))
        with mock.patch.object(vjoy.sys, "platform", "linux"), self.assertRaises(vjoy.VJoyError):
            vjoy.VJoyDevice(1, self.dll)


class FakeKatDll:
    def __init__(self, buf):
        self.calls = []
        fns = dict(
            DeviceCount=2,
            GetDevicesDesc=None,
            GetWalkStatus=lambda serial: sdk.TreadMillData.from_buffer_copy(buf),
            GetLastCalibratedTimeEscaped=12.5,
            ForceConnect=None,
            UnloadSDKLibrary=None,
        )
        for name, r in fns.items():
            setattr(self, name, FakeFn(r, self.calls, name))


class SdkEdgeTest(unittest.TestCase):
    def test_motion_names_and_unknown(self):
        self.assertEqual(sdk.MOTION_TYPES, {0: "static", 1: "skating", 2: "keep_skating", 3: "microaction", 4: "move"})
        s = sdk.parse_walk_data(sdk.TreadMillData.from_buffer_copy(build_buffer(motion=9)))
        self.assertEqual(s.motion, "9")

    def test_non_c2_has_no_extra(self):
        buf = bytearray(build_buffer())
        buf[:64] = b"OtherDevice".ljust(64, b"\0")
        s = sdk.parse_walk_data(sdk.TreadMillData.from_buffer_copy(bytes(buf)))
        self.assertIsNone(s.extra)
        self.assertEqual(s.motion, "?")
        buf[:64] = b"KAT C2 core".ljust(64, b"\0")
        self.assertIsNotNone(sdk.parse_walk_data(sdk.TreadMillData.from_buffer_copy(bytes(buf))).extra)

    def test_calibration_button_is_device_0(self):
        buf = bytearray(build_buffer())
        off = sdk.TreadMillData.deviceDatas.offset
        self.assertFalse(sdk.parse_walk_data(sdk.TreadMillData.from_buffer_copy(bytes(buf))).calibration_button)
        buf[off + 7] = 1  # device 1 pressed
        self.assertFalse(sdk.parse_walk_data(sdk.TreadMillData.from_buffer_copy(bytes(buf))).calibration_button)
        buf[off] = 1  # device 0 pressed
        self.assertTrue(sdk.parse_walk_data(sdk.TreadMillData.from_buffer_copy(bytes(buf))).calibration_button)

    def test_yaw_with_pitch(self):
        h, p = math.radians(30) / 2, math.radians(20) / 2
        q = (
            math.cos(h) * math.sin(p),
            math.sin(h) * math.cos(p),
            -math.sin(h) * math.sin(p),
            math.cos(h) * math.cos(p),
        )
        self.assertAlmostEqual(sdk.yaw_deg(q), 30.0, places=4)

    def test_layout_details(self):
        self.assertEqual(ctypes.sizeof(sdk.DeviceDescription), 63 + 1 + 64 + 4 + 4 + 2 + 2 + 4 + 64)
        self.assertEqual(sdk.DeviceDescription.serialNumber.offset, 64)
        self.assertEqual(sdk.C2ExtraInfo.motionType.offset, 4)

    def test_kat_sdk_with_fake_dll(self):
        fd, path = tempfile.mkstemp(suffix=".dll")
        os.close(fd)
        fake = FakeKatDll(build_buffer(speed=(0.0, 0.0, 2.0)))
        try:
            with (
                mock.patch.object(sdk.ctypes, "CDLL", return_value=fake),
                mock.patch.object(sdk.os, "add_dll_directory", create=True),
            ):
                k = sdk.KatSdk(path)
            self.assertEqual(k.device_count(), 2)
            self.assertAlmostEqual(k.walk_state("ABC").speed[2], 2.0, places=5)
            self.assertIn(("GetWalkStatus", (b"ABC",)), fake.calls)
            self.assertEqual(k.seconds_since_calibration(), 12.5)
            k.force_connect("XY")
            self.assertIn(("ForceConnect", (b"XY",)), fake.calls)
            k.device_description(1)
            self.assertIn(("GetDevicesDesc", (1,)), fake.calls)
            k.unload()
            self.assertEqual(
                fake.called("UnloadSDKLibrary")
                if hasattr(fake, "called")
                else [a for n, a in fake.calls if n == "UnloadSDKLibrary"],
                [()],
            )
            fake.UnloadSDKLibrary = FakeFn(lambda: 1 / 0)
            k.unload()  # errors while unloading are ignored
            with (
                mock.patch.object(sdk.ctypes, "CDLL", side_effect=OSError("bad")),
                mock.patch.object(sdk.os, "add_dll_directory", create=True),
                self.assertRaises(sdk.KatSdkError),
            ):
                sdk.KatSdk(path)
        finally:
            os.remove(path)

    def test_kat_sdk_errors(self):
        with self.assertRaises(sdk.KatSdkError) as cm:
            sdk.KatSdk(os.path.join(tempfile.gettempdir(), "nope", "KATSDKWarpper.dll"))
        self.assertIn("nope", str(cm.exception))
        with mock.patch.object(sdk.sys, "platform", "linux"), self.assertRaises(sdk.KatSdkError):
            sdk.KatSdk("x.dll")
        with mock.patch.object(sdk.ctypes, "sizeof", return_value=4), self.assertRaises(sdk.KatSdkError):
            sdk.KatSdk("x.dll")


class I18nEdgeTest(unittest.TestCase):
    def test_detect_language(self):
        with mock.patch.dict(os.environ, {"KATBRIDGE_LANG": "DE_at"}):
            self.assertEqual(i18n.detect_language(), "de")
        with mock.patch.dict(os.environ, {"KATBRIDGE_LANG": ""}):
            with (
                mock.patch.object(i18n, "_windows_ui_language", return_value="de_DE"),
                mock.patch.object(i18n.sys, "platform", "win32"),
            ):
                self.assertEqual(i18n.detect_language(), "de")
            with (
                mock.patch.object(i18n.sys, "platform", "linux"),
                mock.patch.object(i18n.locale, "getlocale", return_value=("fr_FR", "UTF-8")),
            ):
                self.assertEqual(i18n.detect_language(), "fr")
            with (
                mock.patch.object(i18n.sys, "platform", "linux"),
                mock.patch.object(i18n.locale, "getlocale", return_value=(None, None)),
                mock.patch.dict(os.environ, {"LANG": "it_IT.UTF-8"}),
            ):
                self.assertEqual(i18n.detect_language(), "it")
            with (
                mock.patch.object(i18n, "_windows_ui_language", return_value=""),
                mock.patch.object(i18n.sys, "platform", "win32"),
                mock.patch.object(i18n.locale, "getlocale", return_value=("es_ES", None)),
            ):
                self.assertEqual(i18n.detect_language(), "es")

    def test_lookup(self):
        with mock.patch.object(i18n, "_table", i18n.DE):
            self.assertEqual(i18n._("yes"), "ja")
            self.assertEqual(i18n._("not translated"), "not translated")

    def test_no_duplicate_keys(self):
        tree = ast.parse(open(i18n.__file__, encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict) and len(node.keys) > 20:
                counts = collections.Counter(k.value for k in node.keys)
                self.assertEqual([k for k, n in counts.items() if n > 1], [])


if __name__ == "__main__":
    unittest.main()


class MoreEdgeTest(unittest.TestCase):
    """Second round of surviving mutants."""

    def test_sideways_smoothing_from_rest(self):
        m = StickMapper(StickConfig(vmax=4.0, deadzone=0.0, smooth_tau=0.1, lateral_deadzone=0.0, lateral_gain=1.0))
        x, _, _ = m.update(4.0, 0.0, 0.01)
        self.assertAlmostEqual(x, 1.0 - math.exp(-0.1))

    def test_yaw_reset_clears_output_and_off_mode(self):
        y = YawMapper(YawConfig(smooth_tau=0.0, rate_deadzone=0.0))
        y.update(0.0, 0.01)
        y.update(1.0, 0.01)
        y.reset()
        y.update(5.0, 0.01)
        self.assertEqual(y.update(5.0, 0.0), 0.0)
        off = YawMapper(YawConfig(mode="off", smooth_tau=0.0))
        off.update(0.0, 0.01)
        self.assertEqual(off.update(30.0, 0.01), 0.0)

    def test_rate_smoothing_second_step(self):
        y = YawMapper(YawConfig(rate_deadzone=0.0))
        y.update(0.0, 0.01)
        y.update(1.0, 0.01)
        k = 1 - math.exp(-0.2)
        rate = 100.0 * k
        rate += (100.0 - rate) * k
        self.assertAlmostEqual(y.update(2.0, 0.01), rate / 180.0, places=5)

    def test_layer_defaults_match_command_line(self):
        import bridge
        from katbridge import runner

        p = xrlayer.XrLayerPad.__new__(xrlayer.XrLayerPad)
        p.configure()
        q = xrlayer.XrLayerPad.__new__(xrlayer.XrLayerPad)
        q.configure(**runner.xr_options(bridge.build_parser().parse_args([])))
        self.assertEqual(vars(p), vars(q))
        self.assertEqual(
            (p._output, p._trim, p._smooth, p._speed, p._deadband, p._hand, p._flags),
            (0, 20.0, 0.3, 1.5, 6.0, 0, xrlayer.FLAG_TOUCH),
        )
        import inspect

        a = inspect.signature(xrlayer.XrLayerPad.__init__).parameters
        b = inspect.signature(xrlayer.XrLayerPad.configure).parameters
        self.assertEqual(
            {k: v.default for k, v in a.items() if k != "self"}, {k: v.default for k, v in b.items() if k != "self"}
        )

    def test_pack_optional_fields_default_zero(self):
        v = xrlayer.LAYOUT.unpack(xrlayer.pack_state(1, 1, 2, 0.0, 0.0, 0.0, 0.0, 1, 1, 0, 1))
        self.assertEqual((v[14], v[15], v[16], v[17], v[18]), (0.0, 0.0, 0, 0, 0.0))

    @unittest.skipUnless(sys.platform == "win32", "shared memory is Windows only")
    def test_fresh_pad_writes_zero(self):
        import mmap

        k32 = ctypes.WinDLL("kernel32")
        k32.OpenMutexW.restype = ctypes.c_void_p
        other = k32.OpenMutexW(0x00100000, False, xrlayer.WRITER_MUTEX)
        if other:
            k32.CloseHandle(ctypes.c_void_p(other))
            self.skipTest("bridge.py --backend openxr is running")
        pad = xrlayer.XrLayerPad()
        try:
            pad.update()
            reader = mmap.mmap(-1, xrlayer.LAYOUT.size, tagname=xrlayer.SHM_NAME)
            v = xrlayer.LAYOUT.unpack(reader[: xrlayer.LAYOUT.size])
            reader.close()
            self.assertEqual((v[2], v[3], v[5], v[6], v[7], v[11]), (2, 0, 0.0, 0.0, 0.0, 0))
            self.assertGreater(v[4], 0)
            self.assertEqual(pad.last_tick, v[4])
        finally:
            pad.close()

    def test_vjoy_reset_centers(self):
        t = VJoyEdgeTest("test_device")
        t.setUp()
        try:
            fake = FakeVJoyDll()
            t.device(fake, turn_axis=True)
            self.assertEqual(fake.called("SetAxis"), [(500, 2, 0x30), (500, 2, 0x31), (500, 2, 0x33)])
            fake = FakeVJoyDll(axis_max=1)
            self.assertEqual(t.device(fake).axis_max, 1)
        finally:
            t.tearDown()

    def test_windows_language_wins_over_locale(self):
        with (
            mock.patch.dict(os.environ, {"KATBRIDGE_LANG": ""}),
            mock.patch.object(i18n, "_windows_ui_language", return_value="de_DE"),
            mock.patch.object(i18n.sys, "platform", "win32"),
            mock.patch.object(i18n.locale, "getlocale", return_value=("fr_FR", None)),
        ):
            self.assertEqual(i18n.detect_language(), "de")

    def test_config_under_appdata(self):
        from katbridge import config

        with mock.patch.dict(os.environ, {"KATBRIDGE_CONFIG": "", "APPDATA": os.path.join("X:", "AppData")}):
            self.assertEqual(config.config_path(), os.path.join("X:", "AppData", "KatBridge", "config.json"))
