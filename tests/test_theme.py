"""Tests of the desktop app's look (katbridge.theme): the drawn images, the fallbacks and the moving road marking."""

import struct
import tkinter as tk
import unittest
import zlib
from unittest import mock

from katbridge import theme


def pixels(data):
    """Decodes the PNG files of theme.png: {(x, y): (r, g, b, a)}."""
    width, height = struct.unpack(">II", data[16:24])
    start = data.index(b"IDAT") + 4
    size = struct.unpack(">I", data[start - 8 : start - 4])[0]
    raw = zlib.decompress(data[start : start + size])
    row = 1 + 4 * width
    return {(x, y): tuple(raw[y * row + 1 + 4 * x : y * row + 5 + 4 * x]) for y in range(height) for x in range(width)}


class ImageTest(unittest.TestCase):
    def test_disc(self):
        p = pixels(theme.disc(20, theme.YELLOW))
        self.assertEqual(p[10, 10], (*theme.rgb(theme.YELLOW), 255))
        self.assertEqual(p[0, 0][3], 0)
        self.assertTrue(any(0 < v[3] < 255 for v in p.values()))  # smooth edge

    def test_dial(self):
        p = pixels(theme.dial(60))
        self.assertEqual(p[0, 0][3], 0)
        self.assertEqual(p[20, 20], (*theme.rgb(theme.FIELD), 255))
        self.assertEqual(p[30, 1][:3], theme.rgb(theme.LINE))

    def test_check_box(self):
        off, on = pixels(theme.check_box(16, False)), pixels(theme.check_box(16, True))
        self.assertEqual((off[0, 8][:3], off[8, 8][:3]), (theme.rgb(theme.GREY), theme.rgb(theme.FIELD)))
        self.assertEqual(on[0, 0][:3], theme.rgb(theme.YELLOW))
        self.assertEqual(on[6, 11][:3], theme.rgb(theme.ASPHALT))  # the tick's lower corner

    def test_groove(self):
        p = pixels(theme.groove(17, 4))
        self.assertEqual((p[0, 8][3], p[0, 0][3]), (255, 0))


class ThemeTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.theme = theme.Theme(self.root)

    def test_logo(self):
        with mock.patch.object(self.theme, "scale", 1.5):
            self.assertEqual(self.theme.logo(56).width(), 72)
        with mock.patch.object(self.theme, "scale", 0.5):
            self.assertEqual(self.theme.logo(56).width(), theme.LOGO_SIZES[0])
        with mock.patch.object(theme, "ASSETS", "missing"):
            self.assertIsNone(self.theme.logo(56))

    def test_other_systems(self):
        with mock.patch.object(theme.sys, "platform", "linux"):
            self.assertGreater(theme.system_dpi(self.root), 0)
            self.theme._window(self.root)

    def test_splash(self):
        splash = theme.Splash(self.theme, "claim")
        self.assertEqual(splash.state(), "normal")
        middle = splash.winfo_x() + splash.winfo_width() / 2
        self.assertAlmostEqual(middle, splash.winfo_screenwidth() / 2, delta=2)
        splash.destroy()

    def test_centre_keeps_a_large_window_on_the_screen(self):
        window = mock.Mock(**{"winfo_screenwidth.return_value": 1000, "winfo_screenheight.return_value": 600})
        theme.centre(window, 400, 800)
        window.geometry.assert_called_once_with("+300+0")

    def test_lane(self):
        lane = theme.Lane(self.root, self.theme)
        lane.advance(0.0, False)
        self.assertEqual(lane.find_all(), ())  # nothing changed, nothing drawn
        lane.advance(1.0, True)
        self.assertAlmostEqual(lane.offset, lane.PER_METRE % lane.PERIOD)
        self.assertEqual(lane.color, theme.YELLOW)
        self.assertTrue(lane.find_all())


if __name__ == "__main__":
    unittest.main()
