![KAT Bridge: Your steps in any game](assets/banner.png)

# KAT Bridge

Use a **KAT Walk C2 / C2+ / C2+ Enhanced** treadmill in games that KAT Gateway does not support. The bridge reads
walking data through the official KAT SDK and turns it into one of three outputs:

| Backend | Output | Typical use |
|---|---|---|
| `vigem` (default) | Virtual Xbox 360 gamepad, left stick | Flat or VR games with gamepad support |
| `vjoy` | vJoy DirectInput joystick | Games where an extra XInput pad collides (e.g. with Virtual Desktop's pad), Star Citizen |
| `openxr` | Thumbstick of the VR controllers, injected by an OpenXR API layer | PC VR games on OpenXR: Unreal Engine games brought to VR with [UEVR](https://github.com/praydog/UEVR), and native OpenXR titles |

Tested with a C2+ Enhanced in Star Citizen, Black Mesa, Demo401 (a Titanic walk-through, in VR with UEVR) and Walkabout
Mini Golf (Rift version). For SteamVR games, use
KAT Gateway itself; it supports them better than this bridge could.

```
Treadmill ──USB──> KAT Gateway ──> KATSDKWarpper.dll ──> bridge.py ──> virtual gamepad / vJoy / OpenXR layer ──> game
```

## Requirements (Windows)
- 64-bit Python 3.9+ and the Microsoft Visual C++ Redistributable 2015–2022 (x64)
- **KAT Gateway running.** The SDK DLL finds the Gateway process and loads `KATNativeSDK.dll` from there; without
  Gateway no data arrives. Calibrate as usual (button on the back, or controller gesture in Gateway).
- The **KAT Universal SDK** (`.unitypackage`, built for Gateway 2.2.6 / KAT Industry 3.1.6; works with newer Gateway
  versions). The SDK DLL belongs to KAT and is **not** included here. Download the SDK from KAT and extract the DLL
  yourself (see below).
- `vigem`: `pip install vgamepad` (installs the ViGEmBus driver). `vjoy`: vJoy
  installed. `openxr`: nothing extra at runtime.

## Setup
```
pip install -r requirements.txt
python tools/extract_dll.py "C:\path\to\KAT_Universal_SDK_v1.9.2....unitypackage"   # creates lib\KATSDKWarpper.dll
python probe.py              # 1. does data arrive?
python bridge.py --dry-run   # 2. show stick values, no virtual device
python bridge.py             # 3. virtual Xbox pad
```
`probe.py` should show `DeviceCount >= 1`, lines with `OK`, positive `speed z` when walking forward, and a changing
`yaw` when turning. `DeviceCount = 0` means Gateway is not running, sensors are not paired, or the device is busy.

## Desktop app
```
pythonw gui.py
```
![The desktop app with the Statistics tab](assets/app.png)

A window instead of command line options: choose the output, press **Start**, and watch the live stick, speed and body
angle; the road marking under the title moves with your walking speed. All options below are on the tabs (Walking, VR, Turning, vJoy, Advanced). Changes take effect immediately while
the bridge runs; changing the output, the sprint button or a device restarts the bridge by itself. Settings are saved in
named profiles (for example one per game) in `%APPDATA%\KatBridge\config.json`; "Start the bridge when the app opens"
makes it a one-click start. With Virtual Desktop you can use the app from inside VR through VD's desktop view.
`bridge.py` keeps working as before.

## Walking statistics
KAT Gateway records only SteamVR games. The bridge therefore counts by itself: steps, distance, walking time and an
estimate of the energy used, for every session with the bridge.
- **Desktop app:** the running session is shown under the live view, the totals per profile on the **Statistics** tab.
  Use one profile per game to get statistics per game. Switching the profile begins a new session.
- **Console:** `python bridge.py --backend openxr --stats-name "Demo401"` stores under that name (default `Default`),
  `python bridge.py --show-stats` lists the totals, `--no-stats` stores nothing.
- **Distance factor:** the speed from the SDK is not calibrated, and the raw distance is usually longer than Gateway's.
  To correct it, set the factor to 1, play a SteamVR game with Gateway as usual while the app runs with "Dry run"
  (Advanced tab) switched on, and set the factor to Gateway's distance divided by the app's.
- **Energy** is an estimate for walking on level ground (ACSM formula) from speed and body weight; Gateway uses its own
  formula and will show other numbers.

The sessions are stored only on your PC, in `%APPDATA%\KatBridge\sessions.jsonl`. A dry run counts but stores nothing.

## Shortcuts
| Action | How |
|---|---|
| Recenter the direction | **R** in the console window of `bridge.py` (it needs the keyboard focus), or **Recenter direction** in the desktop app |
| Quit the bridge | **Ctrl+C** in the console, or **Stop** in the desktop app |
| Walking off/on in VR (`openxr`, only with `--xr-gesture on`) | Hold **both thumbstick clicks for 1 second**; turning on also recenters |

**How to recenter:** stand straight, look straight ahead over your body, then press R or the button. Do this when "forward"
is off, and after recalibrating the treadmill in KAT Gateway. With `openxr`, the first value after the start already
aligns the direction, so look straight ahead then, too. From inside VR, reach the desktop app through Virtual Desktop's
desktop view.

Shortcuts of other programs that are useful to know, or that collide with the gesture:

| Program | Shortcut |
|---|---|
| UEVR | **Insert** or **both thumbstick clicks**: open the menu. With the menu open, hold **RT** and press **Y** = recenter view, **B** = reset camera offset, **X** = reset standing origin |
| Virtual Desktop | **Both thumbstick clicks**: performance overlay. **Hold the left menu button**: Virtual Desktop menu |

UEVR's "recenter view" only turns the picture; it does not realign the treadmill.

## Stick mapping (all backends)
Body-relative speed (m/s) becomes the stick: forward = up, backward = down, sideways = left/right.
- `--deadzone` (m/s), `--vmax` (m/s for full deflection), `--expo` (curve, <1 = more deflection when walking slowly),
  `--smooth` (s; the KAT signal is stair-shaped, so some smoothing helps).
  Defaults 0.3 / 4.0 / 1.0 / 0.25; with `--backend openxr` 0.2 / 3.0 / 0.6 / 0.12 for a quicker start.
- Step-change sideways spikes are suppressed (`--strafe-ratio`, `--strafe-deadzone`); real side-stepping passes.
  `--strafe-gain` boosts sideways walking, which is slower than forward walking.
- **Stopping:** the stick returns to 0 when KAT reports `static` or both feet are still (`--stop-mode`, `--stop-hold`,
  `--release`).
- **Sprint:** a button is held above 90 % deflection (`--sprint`, default left stick click; `--sprint none` disables).
- **Turning:** body yaw can drive a rotation axis (`--yaw rate|offset|off`; ViGEm: right stick X, vJoy: Rx).
  `--heading on` instead rotates the walk vector by your body angle (for games where the headset is only a camera,
  e.g. Star Citizen; use `--yaw off` there). **Press R** in the console to recenter ("forward is now").

Run `python bridge.py --help` for all options.

## vJoy
1. In "Configure vJoy", enable axes **X**, **Y** (and **Rx** for turning) and **1 button** on device 1.
2. `python tools/vjoy_test.py` sweeps the axes without the treadmill (watch in "Monitor vJoy").
3. `python bridge.py --backend vjoy`. Options: `--vjoy-id`, `--vjoy-invert-x/-y`, `--vjoy-sprint-button`,
   `--vjoy-dll` (or env `VJOY_DLL`) if the DLL is not in its default location.

## VR games via OpenXR (`--backend openxr`)
VR games read the motion controllers, not a gamepad. `openxr-layer/` is an implicit OpenXR API layer that runs inside
the game and adds the KAT vector to the game's thumbstick action. The game itself is not modified. Requirement: the
game uses OpenXR (UEVR does if you select it, see below; otherwise check the game folder for `openxr_loader.dll`). Games
need free movement with the stick; teleport-only games do not benefit. Tested with Virtual Desktop
(VDXR) as the runtime; other OpenXR runtimes should work the same way.

```
bridge.py ──shared memory "Local\KatBridgeXR"──> OpenXR layer in the game ──> thumbstick action
```

1. **Get the layer DLL:** download `XR_APILAYER_KATBRIDGE_walk.dll` from the
   [Releases](../../releases) page into `openxr-layer\bin\`, or build it yourself with `openxr-layer\build.bat`
   (needs Visual Studio Build Tools with the C++ workload; `build.bat test` also runs the tests against a fake runtime).
2. **Register it**, in an administrator PowerShell: `openxr-layer\install.ps1` (remove with `-Uninstall`).
   This writes one value under `HKLM\SOFTWARE\Khronos\OpenXR\1\ApiLayers\Implicit`.
3. `python bridge.py --backend openxr`, then start the game. In the game, enable smooth locomotion with
   head-relative direction.

### Unreal Engine games with UEVR
1. In the UEVR injector, select **OpenXR** as the runtime (not OpenVR), otherwise the layer is not loaded.
2. Start `python bridge.py --backend openxr`, or the desktop app with the output "VR controllers (OpenXR layer)".
3. Start the game and inject UEVR.
4. In the UEVR menu, set **Movement Orientation** to **Head/HMD**. The default "Game" leaves the direction to the game,
   and the bridge's body direction is then wrong.
5. Look straight ahead over your body and recenter (see [Shortcuts](#shortcuts)).

Leave `--xr-gesture` off: UEVR opens its menu with the same thumbstick clicks.

If nothing moves, open `%LOCALAPPDATA%\KatBridgeXR\layer-<exe>.log`. No file: UEVR is not using OpenXR, or the layer is
not registered. "KAT data arriving" and "Aligned" show that the bridge is connected.

### Options
- `--xr-stick left|right` (default `left`): the stick that receives walking. Most games move with the left stick,
  also when brought to VR with UEVR.
- `--xr-heading body|head` (default `body`): walk where your body points, even while looking around; `head` = walk
  where you look. Body alignment is taken from the first value and with **R** (look straight ahead over your body
  while pressing it) and slowly trimmed while walking (`--xr-trim`, s, 0 = off).
- `--xr-yaw-sign normal|inverted|auto`: direction of KAT yaw. `normal` was measured on a C2+E; if you veer off after
  turning, try `inverted`.
- `--xr-deadband` (6°) and `--xr-smooth` (0.3 s) filter hip sway, which otherwise causes sideways drift at the end of
  steps. Still drifting: `--xr-deadband 10`.
- `--xr-output space`: instead of moving the stick, shift the tracked play space by the walked distance (`--xr-speed`
  m/s at full deflection). Feels great and never touches the controllers, but games usually do not collide room-scale
  movement, so you can walk through walls. `stick` (default) is recommended.
- Only actions bound **exclusively** to the thumbstick in the active controller profile are touched, so walking never
  fires a trigger or button.
- Only one bridge with `--backend openxr` may run at a time; a second one refuses to start.
- `--xr-gesture on|off` (default `off`): see below.

**Walking on/off in VR** (`--xr-gesture on`): hold **both thumbstick clicks for 1 second**. Off by default, because
pressing both thumbsticks also opens the UEVR menu and toggles Virtual Desktop's performance overlay. The controllers
vibrate twice: walking is off (the treadmill no longer moves you). Hold again: one long vibration, walking is on and
the direction is realigned, so look straight ahead over your body while doing it. For this the layer adds its own small
action set to the game's; if a runtime refuses it, the layer log says so and everything else works as before.

### Notes
- The layer is loaded into **every** OpenXR game but does nothing while the bridge is not running. To disable it for
  one launch, set the environment variable `DISABLE_XR_APILAYER_KATBRIDGE_walk=1`; to remove it, run
  `install.ps1 -Uninstall`.
- Diagnostics: `%LOCALAPPDATA%\KatBridgeXR\layer-<exe>.log` (bindings, active profile, alignment). With
  `--log file.csv` the layer also writes `frames-<exe>.csv`.
- Top walking speed is set by the game.
- Walkabout Mini Golf works, but is not a good fit: it only moves forward, without side steps or walking backward, so
  lining up a putt is tedious. It moves with the stick of the putter hand (`--xr-stick right` for right-handers).

## Disclaimer
Not affiliated with KAT VR. Virtual input devices and OpenXR layers are common, but online games may treat injected
input differently; using this in multiplayer or with anti-cheat is at your own risk.

## Language
Console messages and `--help` follow the Windows display language (currently English and German; anything else
falls back to English). Force one with the environment variable `KATBRIDGE_LANG=en` or `de`. Code, comments, logs
and docs are English.

To add a language, add a table to `katbridge/i18n.py` (English text -> translation) and a branch to the `Msg`
helper in `openxr-layer/install.ps1`. `python tools/check_i18n.py` lists missing entries.

## Tests
```
python -m unittest discover -s tests -t .     # Python: mapping, bridge loop, profiles, desktop app, translations
openxr-layer\build.bat test                   # C++ layer against a fake OpenXR runtime
```
The tests are checked with mutation testing: `tools/mutate.py` changes one operator or constant at a time in a copy of
the repository and reports every change the tests do not notice.
```
python tools/mutate.py python                 # a few minutes
python tools/mutate.py cpp                    # rebuilds the layer per mutant, about an hour
```
The logo files in `assets/` are drawn by `tools/make_brand.py` (needs Pillow); the app's colors and fonts are in
`katbridge/theme.py`.

Style and types are enforced with ruff and mypy (settings in `pyproject.toml`) and clang-format
(`openxr-layer/.clang-format`). GitHub Actions runs them on every pull request, together with all tests, a coverage gate
(95 %) and security checks: cppcheck, the MSVC analyser, BinSkim, bandit, PSScriptAnalyzer, Semgrep, gitleaks, pip-audit
and `tools/ci/guard.py` (no SDK files, logs or private data in the repository). `main` only takes pull requests.
```
pip install -r requirements-dev.txt
ruff check . && ruff format . && mypy
clang-format -i openxr-layer/src/*.cpp openxr-layer/src/*.h openxr-layer/tests/*.cpp
```

## License
[MIT](LICENSE). The OpenXR headers in `openxr-layer/include` are © The Khronos Group, Apache-2.0 OR MIT.
The KAT SDK is not part of this repository and is subject to KAT VR's terms.
