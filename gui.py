"""Desktop app for KAT Bridge: start/stop, live view and all settings, stored in profiles.

    pythonw gui.py

Settings take effect immediately while the bridge runs (a few, like the backend, restart it) and are saved
to the selected profile. The command line (bridge.py) keeps working as before.
"""

import math
import queue
import tkinter as tk
from functools import partial
from tkinter import messagebox, simpledialog, ttk
from typing import Any

import bridge
from katbridge import config, stats, theme
from katbridge.i18n import _
from katbridge.runner import SPRINT_BUTTONS, Worker, apply_backend_defaults, stick_defaults

STICK_KEYS = ("vmax", "deadzone", "expo", "smooth")  # default depends on the backend

# (tab, dest, kind, label, options). kind: float (lo, hi, step), int (lo, hi), choice ([(value, label)]),
# onoff / flag (checkbox for "on"/"off" or True/False), text, path
TABS = [
    ("walk", _("Walking")),
    ("vr", _("VR (OpenXR)")),
    ("turn", _("Turning")),
    ("vjoy", _("vJoy")),
    ("more", _("Advanced")),
]


def fields():
    on_off = [("on", _("on")), ("off", _("off"))]
    return [
        ("walk", "vmax", "float", _("Speed for full deflection (m/s)"), (1.0, 6.0, 0.1)),
        ("walk", "deadzone", "float", _("Dead zone (m/s)"), (0.0, 1.0, 0.05)),
        ("walk", "expo", "float", _("Curve (1 = linear, lower = livelier when walking slowly)"), (0.3, 2.0, 0.05)),
        ("walk", "smooth", "float", _("Smoothing (s)"), (0.0, 0.6, 0.01)),
        ("walk", "release", "float", _("Release time when stopping (s)"), (0.0, 0.3, 0.01)),
        (
            "walk",
            "stop_mode",
            "choice",
            _("Standing detection"),
            [
                ("auto", _("motion type or feet")),
                ("motion", _("motion type")),
                ("feet", _("both feet still")),
                ("off", _("off")),
            ],
        ),
        ("walk", "stop_hold", "float", _("Standing time before stopping (s)"), (0.0, 0.5, 0.01)),
        ("walk", "strafe_gain", "float", _("Sideways gain"), (0.0, 4.0, 0.1)),
        ("walk", "strafe_ratio", "float", _("Sideways filter (ratio to forward)"), (0.0, 2.0, 0.05)),
        ("walk", "strafe_deadzone", "float", _("Sideways dead zone (m/s)"), (0.0, 1.5, 0.05)),
        ("walk", "sprint", "choice", _("Sprint button (gamepad)"), [(k, k) for k in sorted(SPRINT_BUTTONS)]),
        ("walk", "sprint_on", "float", _("Sprint above deflection"), (0.5, 1.0, 0.01)),
        ("walk", "sprint_off", "float", _("Sprint ends below deflection"), (0.3, 1.0, 0.01)),
        (
            "vr",
            "xr_hand",
            "choice",
            _("Stick for walking"),
            [("left", _("left")), ("right", _("right"))],
        ),
        (
            "vr",
            "xr_heading",
            "choice",
            _("Walking direction"),
            [("body", _("where the body points")), ("head", _("where you look"))],
        ),
        (
            "vr",
            "xr_output",
            "choice",
            _("Output"),
            [("stick", _("thumbstick (recommended)")), ("space", _("shift play space (no collisions)"))],
        ),
        ("vr", "xr_speed", "float", _("Play space speed (m/s)"), (0.5, 4.0, 0.1)),
        ("vr", "xr_deadband", "float", _("Hip sway dead band (degrees)"), (0.0, 20.0, 0.5)),
        ("vr", "xr_smooth", "float", _("Direction smoothing (s)"), (0.0, 1.0, 0.05)),
        ("vr", "xr_trim", "float", _("Alignment trimming while walking (s, 0 = off)"), (0.0, 60.0, 1.0)),
        (
            "vr",
            "xr_yaw_sign",
            "choice",
            _("KAT turn direction"),
            [("normal", _("normal")), ("inverted", _("inverted")), ("auto", _("detect automatically"))],
        ),
        ("vr", "xr_touch", "onoff", _("Report thumb on stick while walking"), on_off),
        ("vr", "xr_gesture", "onoff", _("In VR: hold both stick clicks for 1 s = walking off/on"), on_off),
        (
            "turn",
            "yaw",
            "choice",
            _("Body turn to rotation axis"),
            [("rate", _("turn speed")), ("offset", _("deviation from start")), ("off", _("off"))],
        ),
        ("turn", "yaw_gain", "float", _("Rotation gain"), (0.0, 3.0, 0.05)),
        ("turn", "yaw_rate_max", "float", _("Turn speed for full deflection (deg/s)"), (30.0, 360.0, 5.0)),
        ("turn", "yaw_deadzone", "float", _("Turn dead zone (deg/s)"), (0.0, 20.0, 0.5)),
        ("turn", "yaw_invert", "flag", _("Invert rotation"), None),
        ("turn", "heading", "onoff", _("Rotate walking by body angle (headset is only a camera)"), on_off),
        ("turn", "heading_invert", "flag", _("Invert that rotation"), None),
        ("vjoy", "vjoy_id", "int", _("vJoy device"), (1, 16)),
        ("vjoy", "vjoy_sprint_button", "int", _("Sprint button (0 = none)"), (0, 32)),
        ("vjoy", "vjoy_invert_y", "flag", _("Invert Y"), None),
        ("vjoy", "vjoy_invert_x", "flag", _("Invert X (sideways)"), None),
        ("vjoy", "vjoy_dll", "path", _("vJoyInterface.dll (empty = standard locations)"), None),
        ("more", "dll", "path", _("KAT SDK DLL"), None),
        ("more", "serial", "text", _("Treadmill serial number (empty = first device)"), None),
        ("more", "rate", "float", _("Poll rate (Hz)"), (30.0, 250.0, 10.0)),
        ("more", "log", "path", _("CSV log for troubleshooting (empty = off)"), None),
        ("more", "dry_run", "flag", _("Dry run: no virtual device, only the live view"), None),
    ]


BACKENDS = [
    ("vigem", _("Xbox 360 gamepad (ViGEm)")),
    ("vjoy", _("vJoy joystick")),
    ("openxr", _("VR controllers (OpenXR layer)")),
]
STATES = {"starting": _("starting ..."), "running": _("running"), "stopped": _("stopped"), "error": _("error")}
STATE_COLORS = {"running": theme.WALK, "starting": theme.YELLOW, "error": theme.STOP}
POLL_MS = 50
CLAIM = _("Your steps in any game")


def _set_rounded(var, step, value):
    var.set(round(round(float(value) / step) * step, 4))


class App:
    def __init__(self, root, cfg_path=None, stats_path=None, look=None):
        self.root = root
        self.cfg_path = cfg_path
        self.stats_path = stats_path or stats.sessions_path()
        self.parser = bridge.build_parser()
        self.defaults_ns = self.parser.parse_args([])
        self.data = config.load(cfg_path)
        self.worker: Any = None
        self.messages: queue.Queue = queue.Queue()
        self.vars: dict[str, Any] = {}
        self._loading = False
        self._apply_job = None
        root.title("KAT Bridge")
        self.theme = look or theme.Theme(root)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self._build()
        self.load_profile(self.data["profile"])
        self._poll()
        if self.data["autostart"]:
            self.start()

    # ---- layout ----

    def _build(self):
        r, px = self.root, self.theme.px
        self._build_header(r)
        self._build_setup(r)
        body = ttk.Frame(r, padding=(px(16), px(12)))
        body.pack(fill="both", expand=True)
        self._build_live(body)

        nb = ttk.Notebook(body)
        nb.pack(side="left", fill="both", expand=True, padx=(px(12), 0))
        pages = {}
        for key, title in [*TABS, ("stats", _("Statistics"))]:
            pages[key] = ttk.Frame(nb, padding=px(14), style="Panel.TFrame")
            pages[key].columnconfigure(1, weight=1)
            nb.add(pages[key], text=title)
        rows = {key: 0 for key, _title in TABS}
        for tab, dest, kind, label, opt in fields():
            self._field(pages[tab], rows[tab], dest, kind, label, opt)
            rows[tab] += 1
        self.autostart_var = tk.BooleanVar(value=self.data["autostart"])
        ttk.Checkbutton(
            pages["more"],
            text=_("Start the bridge when the app opens"),
            variable=self.autostart_var,
            command=self._save_autostart,
            style="Panel.TCheckbutton",
        ).grid(row=rows["more"], column=0, columnspan=3, sticky="w", pady=3)
        self._build_stats(pages["stats"])
        nb.bind("<<NotebookTabChanged>>", lambda _e: self.show_totals())

        self.log = tk.Text(
            r,
            height=4,
            state="disabled",
            wrap="word",
            font=self.theme.text,
            background=theme.FIELD,
            foreground=theme.GREY,
            borderwidth=0,
            highlightthickness=0,
            padx=px(12),
            pady=px(8),
        )
        self.log.pack(fill="x", padx=px(16), pady=(0, px(16)))

    def _build_header(self, r):
        px = self.theme.px
        top = ttk.Frame(r, padding=(px(16), px(14), px(16), px(12)))
        top.pack(fill="x")
        logo = self.theme.logo(56)
        if logo:
            ttk.Label(top, image=logo).pack(side="left", padx=(0, px(14)))
        name = ttk.Frame(top)
        name.pack(side="left")
        ttk.Label(name, text="KAT Bridge", style="Title.TLabel").pack(anchor="w")
        ttk.Label(name, text=CLAIM, style="Claim.TLabel").pack(anchor="w")
        self.start_btn = ttk.Button(top, text=_("Start"), width=9, style="Go.TButton", command=self.toggle)
        self.start_btn.pack(side="right")
        self.state_lbl = ttk.Label(top, text=STATES["stopped"], style="State.TLabel")
        self.state_lbl.pack(side="right", padx=px(16))
        self.lane = theme.Lane(r, self.theme)
        self.lane.pack(fill="x")

    def _build_setup(self, r):
        px = self.theme.px
        bar = ttk.Frame(r, padding=(px(16), px(14), px(16), 0))
        bar.pack(fill="x")
        ttk.Label(bar, text=_("Profile"), style="Grey.TLabel").pack(side="left")
        self.profile_var = tk.StringVar()
        self.profile_box = ttk.Combobox(bar, textvariable=self.profile_var, state="readonly", width=18)
        self.profile_box.bind("<<ComboboxSelected>>", lambda e: self.load_profile(self.profile_var.get()))
        self.profile_box.pack(side="left", padx=px(8))
        ttk.Button(bar, text=_("New ..."), command=self.new_profile).pack(side="left")
        ttk.Button(bar, text=_("Delete"), command=self.delete_profile).pack(side="left", padx=px(6))
        ttk.Button(bar, text=_("Reset to defaults"), command=self.reset_profile).pack(side="left")
        self.vars["backend"] = tk.StringVar()
        self.vars["backend"].trace_add("write", lambda *_a: self.changed())
        self.backend_box = self._choice(bar, "backend", BACKENDS, width=30)
        self.backend_box.pack(side="right")
        ttk.Label(bar, text=_("Output"), style="Grey.TLabel").pack(side="right", padx=px(8))
        self._backend_shown: Any = None

    def _build_live(self, body):
        px = self.theme.px
        live = ttk.Frame(body, padding=px(14), style="Panel.TFrame")
        live.pack(side="left", fill="y")
        size, self.reach = px(170), px(70)
        self.canvas = tk.Canvas(live, width=size, height=size, highlightthickness=0, background=theme.PANEL)
        self.canvas.pack()
        self.centre = size / 2
        self.canvas.create_image(self.centre, self.centre, image=self.theme.image("dial", theme.dial(size)))
        self.dots = {
            True: self.theme.image("dot_on", theme.disc(px(18), theme.YELLOW)),
            False: self.theme.image("dot_off", theme.disc(px(18), theme.LINE)),
        }
        self.dot = self.canvas.create_image(self.centre, self.centre, image=self.dots[False])
        self.live_lbl = ttk.Label(live, justify="left", width=40, style="PanelGrey.TLabel")
        self.live_lbl.pack(pady=px(10))
        ttk.Button(live, text=_("Recenter direction"), command=self.recenter).pack(fill="x")

        ttk.Label(live, text=_("This session"), style="PanelHead.TLabel").pack(anchor="w", pady=(px(16), px(4)))
        grid = ttk.Frame(live, style="Panel.TFrame")
        grid.pack(fill="x")
        self.session_lbls = {}
        for i, (key, label) in enumerate(
            [("steps", _("Steps")), ("distance", _("Distance")), ("time", _("Walking time")), ("kcal", _("kcal"))]
        ):
            row, column = 2 * (i // 2), i % 2
            grid.columnconfigure(column, weight=1, uniform="tile")
            self.session_lbls[key] = ttk.Label(grid, text="0", style="Number.TLabel")
            self.session_lbls[key].grid(row=row, column=column, sticky="w")
            ttk.Label(grid, text=label, style="PanelGrey.TLabel").grid(
                row=row + 1, column=column, sticky="w", pady=(0, px(6))
            )

    def _build_stats(self, page):
        """Weight and distance factor apply to all profiles, so they are not among the profile's fields."""
        page.columnconfigure(1, weight=1)
        self.person_vars = {}
        for row, (key, label, lo, hi, step) in enumerate(
            [
                ("weight", _("Body weight (kg, for the energy estimate)"), 20, 250, 1),
                ("distance_scale", _("Distance factor (KAT Gateway's distance / this distance)"), 0.1, 3.0, 0.01),
            ]
        ):
            page.rowconfigure(row, pad=self.theme.px(6))
            var = self.person_vars[key] = tk.DoubleVar(value=self.data[key])
            ttk.Label(page, text=label, style="Panel.TLabel").grid(row=row, column=0, sticky="w", pady=3, padx=(0, 8))
            ttk.Spinbox(page, from_=lo, to=hi, increment=step, textvariable=var, width=7).grid(
                row=row, column=1, sticky="e"
            )
            var.trace_add("write", lambda *_a: self._save_person())
        columns = [
            ("name", _("Profile"), 130),
            ("sessions", _("Sessions"), 70),
            ("time", _("Walking time"), 80),
            ("steps", _("Steps"), 70),
            ("distance", _("Distance"), 80),
            ("kcal", _("kcal"), 60),
        ]
        self.totals = ttk.Treeview(page, columns=[c for c, _t, _w in columns], show="headings", height=8)
        for key, title, width in columns:
            self.totals.heading(key, text=title, anchor="w" if key == "name" else "e")
            self.totals.column(key, width=width, anchor="w" if key == "name" else "e")
        self.totals.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(12, 0))
        page.rowconfigure(2, weight=1)

    def _choice(self, parent, dest, options, width=28):
        labels = [lbl for _v, lbl in options]
        box = ttk.Combobox(parent, values=labels, state="readonly", width=width)
        var = self.vars[dest]

        def from_var(*_a):
            box.set(dict(options).get(var.get(), var.get()))

        def to_var(_e):
            var.set(options[labels.index(box.get())][0])

        var.trace_add("write", from_var)
        box.bind("<<ComboboxSelected>>", to_var)
        return box

    def _field(self, page, row, dest, kind, label, opt):
        var: Any
        page.rowconfigure(row, pad=self.theme.px(6))
        if kind in ("flag", "onoff"):
            var = tk.BooleanVar()
            ttk.Checkbutton(page, text=label, variable=var, style="Panel.TCheckbutton").grid(
                row=row, column=0, columnspan=3, sticky="w", pady=3
            )
        else:
            ttk.Label(page, text=label, style="Panel.TLabel").grid(row=row, column=0, sticky="w", pady=3, padx=(0, 8))
            if kind == "float":
                lo, hi, step = opt
                var = tk.DoubleVar()
                ttk.Scale(
                    page,
                    from_=lo,
                    to=hi,
                    variable=var,
                    style="Panel.Horizontal.TScale",
                    command=partial(_set_rounded, var, step),
                ).grid(row=row, column=1, sticky="ew", padx=(0, 10))
                ttk.Spinbox(page, from_=lo, to=hi, increment=step, textvariable=var, width=7).grid(row=row, column=2)
            elif kind == "int":
                var = tk.IntVar()
                ttk.Spinbox(page, from_=opt[0], to=opt[1], textvariable=var, width=7).grid(
                    row=row, column=2, sticky="e"
                )
            elif kind == "choice":
                var = tk.StringVar()
                self.vars[dest] = var
                self._choice(page, dest, opt).grid(row=row, column=1, columnspan=2, sticky="ew")
            else:
                var = tk.StringVar()
                ttk.Entry(page, textvariable=var).grid(row=row, column=1, columnspan=2, sticky="ew")
        self.vars[dest] = var
        var._kind = kind
        var.trace_add("write", lambda *_a: self.changed())

    # ---- values <-> args ----

    def _set_var(self, dest, value):
        var = self.vars[dest]
        kind = getattr(var, "_kind", "choice")
        if kind == "onoff":
            var.set(value == "on")
        elif kind in ("text", "path"):
            var.set(value or "")
        else:
            var.set(value)

    def _get_var(self, dest):
        var = self.vars[dest]
        kind = getattr(var, "_kind", "choice")
        try:
            v = var.get()
        except (tk.TclError, ValueError):  # half-typed number
            return None
        if kind == "onoff":
            return "on" if v else "off"
        if kind == "path":
            return v.strip() or self.defaults_ns.__dict__[dest]  # empty = default location
        return v

    def collect(self):
        """Current widgets -> argparse Namespace (None for a half-typed number)."""
        args = self.parser.parse_args([])
        for dest in self.vars:
            v = self._get_var(dest)
            if v is None and getattr(self.vars[dest], "_kind", "") in ("float", "int"):
                return None
            setattr(args, dest, v)
        return args

    def profile_values(self, args):
        """What the profile stores: only changed options; stick options matching the backend default as None."""
        keys = list(self.vars)
        for k, v in stick_defaults(args.backend).items():
            if abs(getattr(args, k) - v) < 1e-9:
                setattr(args, k, None)
        return config.changed_values(self.parser, args, keys)

    def load_profile(self, name):
        self.data["profile"] = name
        self.profile_box["values"] = sorted(self.data["profiles"])
        self.profile_var.set(name)
        args = apply_backend_defaults(config.args_from(self.parser, self.data["profiles"][name]))
        self._loading = True
        try:
            for dest in self.vars:
                self._set_var(dest, getattr(args, dest))
            self._backend_shown = args.backend
        finally:
            self._loading = False
        self.changed()

    def changed(self):
        if self._loading:
            return
        # backend switched: stick options still at the old backend's default follow the new one
        backend = self.vars["backend"].get()
        if self._backend_shown and backend != self._backend_shown:
            old, new = stick_defaults(self._backend_shown), stick_defaults(backend)
            self._backend_shown = backend
            self._loading = True
            try:
                for k in STICK_KEYS:
                    if abs((self._get_var(k) or 0.0) - old[k]) < 1e-9:
                        self.vars[k].set(new[k])
            finally:
                self._loading = False
        if self._apply_job:
            self.root.after_cancel(self._apply_job)
        self._apply_job = self.root.after(300, self.apply)

    def apply(self):
        self._apply_job = None
        args = self.collect()
        if args is None:
            return
        self.data["profiles"][self.data["profile"]] = self.profile_values(self.collect())
        self.save()
        if self.worker and self.worker.is_alive():
            session = self.worker.session
            if session.name != self.data["profile"] or (session.path is None) != args.dry_run:
                self.worker.session = self.new_session(args)  # the walking so far belongs to the previous one
            self.worker.update(args)

    def save(self):
        try:
            config.save(self.data, self.cfg_path)
        except OSError as e:
            self.say(_("Cannot save settings: {e}").format(e=e))

    # ---- profiles ----

    def new_profile(self):
        name = simpledialog.askstring(
            _("New profile"), _("Name of the new profile (copy of the current one):"), parent=self.root
        )
        if not name or not name.strip():
            return
        name = name.strip()
        self.data["profiles"][name] = dict(self.data["profiles"][self.data["profile"]])
        self.load_profile(name)

    def delete_profile(self):
        if len(self.data["profiles"]) <= 1:
            return
        name = self.data["profile"]
        if not messagebox.askyesno(
            _("Delete profile"), _('Delete profile "{name}"?').format(name=name), parent=self.root
        ):
            return
        del self.data["profiles"][name]
        self.load_profile(min(self.data["profiles"]))

    def reset_profile(self):
        self.data["profiles"][self.data["profile"]] = {}
        self.load_profile(self.data["profile"])

    def _save_autostart(self):
        self.data["autostart"] = self.autostart_var.get()
        self.save()

    # ---- statistics ----

    def new_session(self, args):
        """Counts for the current profile; a dry run stores nothing."""
        return stats.Session(
            self.data["profile"],
            weight=self.data["weight"],
            scale=self.data["distance_scale"],
            path=None if args.dry_run else self.stats_path,
        )

    def _save_person(self):
        for key, var in self.person_vars.items():
            try:
                self.data[key] = config.positive(var.get(), self.data[key])
            except tk.TclError:  # half-typed number
                continue
        if self.worker and self.worker.is_alive():
            self.worker.session.weight = self.data["weight"]
            self.worker.session.scale = self.data["distance_scale"]
        self.save()

    def show_totals(self):
        records = {r["id"]: r for r in stats.load(self.stats_path)}
        if self.worker and self.worker.is_alive() and self.worker.session.path:
            current = self.worker.session.record()
            records[current["id"]] = current
        self.totals.delete(*self.totals.get_children())
        for name, t in stats.totals(records.values()).items():
            self.totals.insert(
                "",
                "end",
                values=(
                    name,
                    t["sessions"],
                    stats.fmt_time(t["walk_s"]),
                    t["steps"],
                    stats.fmt_distance(t["distance_m"]),
                    f"{t['kcal']:.0f}",
                ),
            )

    def _show_session(self):
        r = self.worker.session.record()
        shown = {
            "steps": r["steps"],
            "distance": stats.fmt_distance(r["distance_m"]),
            "time": stats.fmt_time(r["walk_s"]),
            "kcal": f"{r['kcal']:.0f}",
        }
        for key, value in shown.items():
            self.session_lbls[key].configure(text=value)

    # ---- bridge ----

    def toggle(self):
        if self.worker and self.worker.is_alive():
            self.worker.stop()
        else:
            self.start()

    def start(self):
        args = self.collect()
        if args is None:
            return
        self.worker = Worker(args, say=self.say, session=self.new_session(args))
        self.worker.start()

    def recenter(self):
        if self.worker and self.worker.is_alive():
            self.worker.recenter()

    def say(self, text):
        self.messages.put(text)  # called from the worker thread

    def _poll(self):
        while True:
            try:
                text = self.messages.get_nowait()
            except queue.Empty:
                break
            self.log.configure(state="normal")
            self.log.insert("end", text + "\n")
            self.log.delete("1.0", "end-200l")
            self.log.see("end")
            self.log.configure(state="disabled")
        alive = self.worker is not None and self.worker.is_alive()
        state = self.worker.state if self.worker else "stopped"
        self.state_lbl.configure(text=STATES.get(state, state), foreground=STATE_COLORS.get(state, theme.GREY))
        self.start_btn.configure(
            text=_("Stop") if alive else _("Start"), style="Halt.Go.TButton" if alive else "Go.TButton"
        )
        st = self.worker.status if alive else None
        if self.worker:
            self._show_session()
        moving = st is not None and st.connected
        speed = math.hypot(st.vx, st.vz) if st is not None and moving and not st.stop else 0.0
        self.lane.advance(speed * POLL_MS / 1000, moving)
        x, y = (st.x, st.y) if st is not None else (0.0, 0.0)
        self.canvas.coords(self.dot, self.centre + x * self.reach, self.centre - y * self.reach)
        self.canvas.itemconfigure(self.dot, image=self.dots[moving])
        if st is not None:
            yes, no = _("yes"), _("no")
            self.live_lbl.configure(
                text="\n".join(
                    [
                        (
                            _("Treadmill connected: {name}").format(name=st.name)
                            if st.connected
                            else _("Treadmill not connected")
                        ),
                        _("Speed: sideways {x:+.2f}, forward {z:+.2f} m/s").format(x=st.vx, z=st.vz),
                        _("Stick: x {x:+.2f}, y {y:+.2f}").format(x=st.x, y=st.y),
                        _("Body angle: {yaw:+.0f} degrees").format(yaw=st.yaw),
                        _("Standing: {stop}   Sprint: {sprint}").format(
                            stop=yes if st.stop else no, sprint=yes if st.sprint else no
                        ),
                    ]
                )
            )
        else:
            self.live_lbl.configure(text=_("Press Start to run the bridge.") + "\n" * 4)  # as high as the live view
        self.root.after(POLL_MS, self._poll)

    def quit(self):
        if self.worker and self.worker.is_alive():
            self.worker.stop()
            self.worker.join(3.0)
        if self._apply_job:
            self.root.after_cancel(self._apply_job)
            self.apply()
        self.root.destroy()


def main():
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-DPI screens
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("kashban.KatBridge")  # own taskbar icon
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    root.withdraw()  # shown when it is complete
    look = theme.Theme(root)
    splash = theme.Splash(look, CLAIM)
    try:
        App(root, look=look)
        root.update_idletasks()
        theme.centre(root, root.winfo_reqwidth(), root.winfo_reqheight())
        root.deiconify()
        root.update()
    finally:
        splash.destroy()
    root.mainloop()


if __name__ == "__main__":
    main()
