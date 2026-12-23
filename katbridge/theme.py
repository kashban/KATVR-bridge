"""Look of the desktop app: asphalt, road-marking yellow and the lettering of road signs.

Only tkinter is needed. ttk's own check boxes and sliders do not scale on high-DPI screens, and a canvas draws
hard edges, so the few round shapes are drawn here with smooth edges and handed to Tk as PNG data.
"""

import contextlib
import math
import os
import struct
import sys
import tkinter as tk
import zlib
from tkinter import font, ttk

ASPHALT = "#24282d"  # window
PANEL = "#2e3339"  # areas on it
FIELD = "#1b1e22"  # inputs, the stick dial
LINE = "#4b525a"
CHALK = "#f1efe8"  # text
GREY = "#a9afb5"  # secondary text
YELLOW = "#ffc21a"  # road marking: the main button, what is selected, values that can be changed
WALK = "#4fc884"  # the green of a pedestrian light: running, connected
STOP = "#ff6b57"

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
LOGO_SIZES = (48, 72, 96, 144)


def rgb(color):
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))


def png(width, height, pixel):
    """PNG data; pixel(x, y) gives (color, coverage 0..1) for the centre of each pixel."""
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            color, alpha = pixel(x + 0.5, y + 0.5)
            rows += bytes((*rgb(color), round(255 * max(0.0, min(1.0, alpha)))))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b"")
    )


def disc(size, color):
    c = size / 2
    return png(size, size, lambda x, y: (color, c - math.hypot(x - c, y - c)))


def dial(size):
    """The stick's range: a filled ring with a cross."""
    c = size / 2
    line = max(1.0, size / 180)

    def pixel(x, y):
        d = math.hypot(x - c, y - c)
        if c - d < 2 * line:
            return LINE, c - d
        on_cross = min(abs(x - c), abs(y - c)) < line / 2 + 0.01
        return (PANEL if on_cross else FIELD), 1.0

    return png(size, size, pixel)


def check_box(size, on):
    """A box; when on, filled and with a tick."""
    line = max(1.0, size / 16)
    points = [(size * x, size * y) for x, y in ((0.22, 0.52), (0.42, 0.72), (0.78, 0.30))]

    def distance(x, y, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        u = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)))
        return math.hypot(x - a[0] - u * dx, y - a[1] - u * dy)

    def pixel(x, y):
        if not on:
            edge = min(x, y, size - x, size - y)
            return (GREY if edge < line else FIELD), 1.0
        d = min(distance(x, y, *points[:2]), distance(x, y, *points[1:]))
        k = max(0.0, min(1.0, size * 0.075 - d + 0.5))
        mixed = [round(a + (b - a) * k) for a, b in zip(rgb(YELLOW), rgb(ASPHALT))]
        return "#{:02x}{:02x}{:02x}".format(*mixed), 1.0

    return png(size, size, pixel)


def groove(height, width=600):
    """The slider's track: a thin line in the middle of a transparent strip. Tk repeats it to the slider's width,
    which is very slow for a narrow image (a second for the whole window), so it is as wide as a slider gets."""
    half = max(1.0, height / 14)
    return png(width, height, lambda _x, y: (LINE, half - abs(y - height / 2) + 0.5))


def system_dpi(root):
    if sys.platform == "win32":
        import ctypes

        with contextlib.suppress(AttributeError, OSError):
            return ctypes.windll.user32.GetDpiForSystem()
    return root.winfo_fpixels("1i")


class Theme:
    """Applies the look to a root window. Keeps the images alive; px() converts from 96-DPI pixels."""

    def __init__(self, root):
        self.root = root
        self.scale = max(1.0, system_dpi(root) / 96)
        root.tk.call("tk", "scaling", self.scale * 96 / 72)  # Tk itself may still assume 96 DPI
        sign = "Bahnschrift" if "Bahnschrift" in font.families(root) else "Segoe UI"
        self.text = ("Segoe UI", 10)
        self.sign = (sign, 11)
        self.title = (sign, 24, "bold")
        self.number = (sign, 19, "bold")
        self.images = {}
        for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont"):  # entries ignore the font of the ttk style
            font.nametofont(name, root).configure(family=self.text[0], size=self.text[1], weight="normal")
        root.configure(background=ASPHALT)
        self._styles(ttk.Style(root))
        self._window(root)

    def px(self, n):
        return round(n * self.scale)

    def image(self, name, data):
        self.images[name] = tk.PhotoImage(master=self.root, data=data)
        return self.images[name]

    def logo(self, size):
        """The mark, not larger than size (in 96-DPI pixels); None if the file is missing."""
        fits = [n for n in LOGO_SIZES if n <= self.px(size)] or LOGO_SIZES[:1]
        try:
            with open(os.path.join(ASSETS, f"logo-{fits[-1]}.png"), "rb") as f:
                return self.image(f"logo-{fits[-1]}", f.read())
        except OSError:
            return None

    def _window(self, root):
        """Icon and a dark title bar."""
        with contextlib.suppress(tk.TclError):
            root.iconbitmap(default=os.path.join(ASSETS, "katbridge.ico"))
        if sys.platform != "win32":
            return
        import ctypes

        with contextlib.suppress(AttributeError, OSError):
            root.update_idletasks()
            on = ctypes.c_int(1)
            frame = ctypes.c_void_p(int(root.wm_frame(), 16))
            ctypes.windll.dwmapi.DwmSetWindowAttribute(frame, 20, ctypes.byref(on), 4)  # immersive dark mode

    def _styles(self, s):
        px = self.px
        s.theme_use("clam")
        s.configure(
            ".",
            background=ASPHALT,
            foreground=CHALK,
            fieldbackground=FIELD,
            bordercolor=LINE,
            lightcolor=ASPHALT,
            darkcolor=ASPHALT,
            troughcolor=FIELD,
            arrowcolor=CHALK,
            insertcolor=CHALK,
            selectbackground=YELLOW,
            selectforeground=ASPHALT,
            focuscolor=YELLOW,
            font=self.text,
        )
        for name in ("TFrame", "TLabel", "TCheckbutton", "TScale"):
            s.configure("Panel." + name, background=PANEL)
        s.map("Panel.TCheckbutton", background=[("active", PANEL)])
        s.map("TCheckbutton", background=[("active", ASPHALT)])
        s.configure("Title.TLabel", font=self.title)
        s.configure("Claim.TLabel", font=self.sign, foreground=YELLOW)
        s.configure("Grey.TLabel", foreground=GREY)
        s.configure("PanelGrey.TLabel", background=PANEL, foreground=GREY)
        s.configure("PanelHead.TLabel", background=PANEL, font=self.sign)
        s.configure("Number.TLabel", background=PANEL, font=self.number)
        s.configure("State.TLabel", font=self.sign)

        flat = {"borderwidth": 1, "relief": "raised", "lightcolor": PANEL, "darkcolor": PANEL, "bordercolor": LINE}
        s.configure("TButton", background=PANEL, padding=(px(10), px(4)), **flat)
        s.map("TButton", background=[("active", LINE)], bordercolor=[("focus", YELLOW)])
        s.configure("Go.TButton", font=(self.sign[0], 13, "bold"), padding=(px(18), px(8)))
        s.configure("Go.TButton", background=YELLOW, foreground=ASPHALT, bordercolor=YELLOW)
        s.configure("Go.TButton", lightcolor=YELLOW, darkcolor=YELLOW)
        s.map("Go.TButton", background=[("active", "#ffd24f")], bordercolor=[("focus", CHALK)])
        s.configure("Halt.Go.TButton", background=ASPHALT, foreground=CHALK, bordercolor=GREY)
        s.configure("Halt.Go.TButton", lightcolor=ASPHALT, darkcolor=ASPHALT)
        s.map("Halt.Go.TButton", background=[("active", LINE)], bordercolor=[("focus", YELLOW)])

        s.configure("TNotebook", background=ASPHALT, borderwidth=0, tabmargins=0, bordercolor=PANEL)
        s.configure("TNotebook", lightcolor=PANEL, darkcolor=PANEL)
        s.configure("TNotebook.Tab", font=self.sign, padding=(px(13), px(7)), borderwidth=0)
        s.configure("TNotebook.Tab", background=ASPHALT, foreground=GREY, bordercolor=ASPHALT)
        s.map(
            "TNotebook.Tab",
            background=[("selected", YELLOW), ("active", PANEL)],
            foreground=[("selected", ASPHALT), ("active", CHALK)],
            lightcolor=[("selected", YELLOW)],
            bordercolor=[("selected", YELLOW)],
            padding=[("selected", (px(13), px(7)))],
            expand=[("selected", (0, 0, 0, 0))],
        )

        for name in ("TCombobox", "TSpinbox", "TEntry"):
            s.configure(name, padding=(px(6), px(3)), lightcolor=FIELD, darkcolor=FIELD, background=PANEL)
            s.map(name, bordercolor=[("focus", YELLOW)], lightcolor=[("focus", FIELD)])
        s.configure("TCombobox", arrowsize=px(13))
        s.configure("TSpinbox", arrowsize=px(11))
        s.map(
            "TCombobox",
            fieldbackground=[("readonly", FIELD)],
            foreground=[("readonly", CHALK)],
            selectbackground=[("readonly", FIELD)],
            selectforeground=[("readonly", CHALK)],
        )
        for option, value in (
            ("background", FIELD),
            ("foreground", CHALK),
            ("selectBackground", YELLOW),
            ("selectForeground", ASPHALT),
            ("font", "{Segoe UI} 10"),
        ):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

        line = font.Font(root=self.root, font=self.text).metrics("linespace")
        s.configure("Treeview", background=FIELD, bordercolor=FIELD, lightcolor=FIELD, darkcolor=FIELD, borderwidth=0)
        s.configure("Treeview", rowheight=line + px(8))  # does not follow the font by itself
        s.map("Treeview", background=[("selected", LINE)], foreground=[("selected", CHALK)])
        s.configure("Treeview.Heading", background=PANEL, foreground=GREY, relief="flat", padding=(px(3), px(4)))
        s.configure("Treeview.Heading", bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
        s.map("Treeview.Heading", background=[("active", PANEL)])

        box = px(17)
        s.element_create(
            "Kat.check",
            "image",
            self.image("check_off", check_box(box, False)),
            ("selected", self.image("check_on", check_box(box, True))),
            width=box + px(8),
            sticky="w",
        )
        s.layout(
            "TCheckbutton",
            [
                (
                    "Checkbutton.focus",
                    {
                        "sticky": "w",
                        "children": [
                            ("Kat.check", {"side": "left", "sticky": ""}),
                            ("Checkbutton.label", {"side": "left"}),
                        ],
                    },
                )
            ],
        )
        s.layout("Panel.TCheckbutton", s.layout("TCheckbutton"))
        knob = px(17)
        s.element_create("Kat.trough", "image", self.image("groove", groove(knob)), border=1, sticky="ew")
        s.element_create("Kat.slider", "image", self.image("knob", disc(knob, YELLOW)), sticky="")
        s.layout(
            "Horizontal.TScale",
            [("Kat.trough", {"sticky": "ew", "children": [("Kat.slider", {"side": "left", "sticky": ""})]})],
        )
        s.layout("Panel.Horizontal.TScale", s.layout("Horizontal.TScale"))
        s.configure("Panel.Horizontal.TScale", background=PANEL)


def centre(window, width, height):
    x, y = (window.winfo_screenwidth() - width) // 2, (window.winfo_screenheight() - height) // 2
    window.geometry(f"+{max(0, x)}+{max(0, y)}")


class Splash(tk.Toplevel):
    """Logo and name while the window is built behind it. destroy() it when the window is there."""

    def __init__(self, look, claim):
        super().__init__(look.root, background=ASPHALT, highlightthickness=1, highlightbackground=LINE)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        px = look.px
        logo = look.logo(96)
        if logo:
            ttk.Label(self, image=logo).pack(pady=(px(28), px(12)))
        ttk.Label(self, text="KAT Bridge", style="Title.TLabel").pack(padx=px(80))
        ttk.Label(self, text=claim, style="Claim.TLabel").pack(pady=(0, px(20)))
        lane = Lane(self, look)
        lane.color = YELLOW
        lane.pack(fill="x", pady=(0, px(20)))
        self.update_idletasks()
        centre(self, self.winfo_reqwidth(), self.winfo_reqheight())
        self.deiconify()
        self.update()


class Lane(tk.Canvas):
    """The road marking under the title. It moves with the walking speed, so one sees at once that data arrives."""

    PERIOD, DASH, SLANT = 64, 40, 6  # 96-DPI pixels
    PER_METRE = 90  # pixels the marking moves for one metre

    def __init__(self, parent, theme):
        self.px = theme.px
        super().__init__(parent, height=self.px(8), background=ASPHALT, highlightthickness=0)
        self.offset = 0.0
        self.color = LINE
        self.bind("<Configure>", lambda _e: self.draw())

    def advance(self, metres, active):
        color = YELLOW if active else LINE
        if metres == 0 and color == self.color:
            return
        self.color = color
        self.offset = (self.offset + metres * self.PER_METRE) % self.PERIOD
        self.draw()

    def draw(self):
        self.delete("all")
        px, height = self.px, self.px(8)
        x = -self.offset - self.PERIOD
        while px(x) < self.winfo_width():
            a, b, slant = px(x), px(x + self.DASH), px(self.SLANT)
            self.create_polygon(a + slant, 0, b + slant, 0, b, height, a, height, fill=self.color)
            x += self.PERIOD
