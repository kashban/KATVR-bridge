"""User-facing messages in the language of the system.

Source strings are English; other languages map the English text to a translation. Unknown
languages and missing entries fall back to English. Override with KATBRIDGE_LANG=en|de.

    from katbridge.i18n import _
    print(_("Treadmill connected: {name}").format(name=name))
"""

import locale
import os
import sys

# fmt: off  (keep 'English': 'translation' pairs readable)
DE = {
    # bridge.py
    "Send KAT walking data to games as a virtual gamepad, vJoy joystick or OpenXR thumbstick.": "KAT-Laufdaten als virtuelles Gamepad, vJoy-Joystick oder OpenXR-Thumbstick an Spiele geben.",
    "Path to KATSDKWarpper.dll": "Pfad zu KATSDKWarpper.dll",
    "Treadmill serial number; empty = first device": "Seriennummer des Laufbands; leer = erstes Gerät",
    "Do not create a virtual device, only show the values": "Kein virtuelles Gerät erzeugen, nur Werte anzeigen",
    "vigem = virtual Xbox 360 pad (XInput), vjoy = DirectInput joystick, "
    "openxr = VR controller thumbstick via the OpenXR layer (openxr-layer/)": "vigem = virtuelles Xbox-360-Pad (XInput), vjoy = DirectInput-Joystick, "
    "openxr = Thumbstick der VR-Controller über den OpenXR-Layer (openxr-layer/)",
    "openxr: body = walk where the body points, head = walk where you look": "openxr: body = Laufrichtung folgt dem Körper, head = dem Blick",
    "openxr: stick that receives walking (most games, also with UEVR, move with the left stick)": "openxr: Stick, auf den die Laufbewegung geht (die meisten Spiele, auch mit UEVR, bewegen mit dem linken Stick)",
    "openxr: seconds over which the body-to-head alignment is trimmed while walking (0 = off)": "openxr: Sekunden, in denen die Körper-Kopf-Ausrichtung beim Gehen nachgeführt wird (0 = aus)",
    "openxr: direction of KAT yaw (measured on a C2+E: normal); auto detects it from joint head/body turns": "openxr: Drehsinn des KAT-Yaw (am C2+E gemessen: normal); auto erkennt ihn aus gemeinsamen "
    "Kopf-/Körperdrehungen",
    "openxr: degrees; smaller body-to-head angles (hip sway) barely steer, full effect at twice the value": "openxr: Grad; kleinere Körper-Kopf-Winkel (Hüftschwung) lenken kaum, ab dem Doppelten voll",
    "openxr: smoothing of the body-to-head angle in s (0 = off)": "openxr: Glättung des Körper-Kopf-Winkels in s (0 = aus)",
    "openxr: stick = move the thumbstick, space = shift the play space (the game sees real walking, "
    "no controller input; games usually do not collide this movement)": "openxr: stick = Thumbstick bewegen, space = Spielraum verschieben (das Spiel sieht echtes Gehen, "
    "keine Controller-Eingabe; Spiele kollidieren diese Bewegung meist nicht)",
    "openxr space: walking speed in the game (m/s) at full deflection": "openxr space: Gehgeschwindigkeit im Spiel (m/s) bei vollem Ausschlag",
    "openxr: also report 'thumb on stick' while walking, like real stick use": "openxr: beim Gehen auch 'Daumen auf dem Stick' melden, wie bei echter Stickbedienung",
    "vJoy device number": "vJoy-Gerätenummer",
    "Path to vJoyInterface.dll (default: standard locations)": "Pfad zu vJoyInterface.dll (sonst Standardpfade)",
    "vJoy button for sprint (0 = none)": "vJoy-Taste für Sprint (0 = keine)",
    "Invert Y (default like a real stick: forward = low axis value)": "Y umdrehen (Standard wie echter Stick: vorwärts = kleiner Achsenwert)",
    "Invert X (sideways)": "X (seitlich) umdrehen",
    "Poll rate in Hz": "Abfragefrequenz in Hz",
    "Speed (m/s) for full stick deflection (default {d}, openxr 3.0)": "Geschwindigkeit (m/s) für vollen Stickausschlag (Standard {d}, openxr 3.0)",
    "Dead zone in m/s (default {d}, openxr 0.2)": "Totzone in m/s (Standard {d}, openxr 0.2)",
    "Curve, 1 = linear, <1 = more deflection when walking slowly (default {d}, openxr 0.6)": "Kurvenform, 1 = linear, <1 = mehr Ausschlag bei langsamem Gehen (Standard {d}, openxr 0.6)",
    "Smoothing time constant in s, 0 = off (default 0.25, openxr 0.12). The KAT signal is stair-shaped; "
    "smaller = more direct, larger = calmer": "Glättung (Zeitkonstante in s), 0 = aus (Standard 0.25, openxr 0.12). Das KAT-Signal ist "
    "treppenförmig; kleiner = direkter, größer = ruhiger",
    "Gain for sideways movement (0 = off)": "Faktor für seitliche Bewegung (0 = aus)",
    "Sideways values only count if |x| >= ratio*|z| (suppresses spikes while walking; 0 = off)": "Seitliche Werte zählen nur, wenn |x| >= ratio*|z| (unterdrückt Ausreißer beim Gehen; 0 = aus)",
    "Sideways values below this (m/s) are ignored": "Seitliche Werte darunter (m/s) werden ignoriert",
    "Button held while walking fast": "Taste, die bei schnellem Gehen gedrückt wird",
    "Sprint starts above this stick deflection": "Sprint beginnt ab diesem Stickausschlag",
    "Sprint ends below this stick deflection": "Sprint endet unter diesem Stickausschlag",
    "Rotate the walk direction by the body angle (for games where the headset is only a camera). "
    "Press R in the console to recenter (now = forward)": "Bewegungsrichtung um den Körperwinkel drehen (für Spiele, in denen das Headset nur Kamera ist). "
    "Taste R in der Konsole richtet neu aus (jetzt = vorwärts)",
    "Invert the direction of --heading": "Drehsinn von --heading umkehren",
    "Body turn -> rotation axis (vJoy: Rx, ViGEm: right stick X). rate = turn speed, "
    "offset = deviation from the start direction, off = disabled": "Körperdrehung -> Drehachse (vJoy: Rx, ViGEm: rechter Stick X). rate = Drehgeschwindigkeit, "
    "offset = Abweichung von der Startrichtung, off = aus",
    "Gain for the rotation axis": "Faktor für die Drehachse",
    "Degrees/s for full deflection (rate)": "Grad/s für vollen Ausschlag (rate)",
    "Degrees/s below which there is no rotation (rate)": "Grad/s, darunter keine Drehung (rate)",
    "Invert the rotation direction": "Drehrichtung umkehren",
    "Standing detection: motion = motionType static, feet = both feet still, auto = either": "Stehen-Erkennung: motion = motionType static, feet = beide Füße ruhig, auto = eins von beiden",
    "Seconds of standing before movement goes to 0": "Sekunden Stehen, bevor die Bewegung auf 0 geht",
    "Time constant (s) when releasing / standing": "Zeitkonstante (s) beim Zurücknehmen/Stehen",
    "Do not hide the KAT DLL's console messages at startup": "Konsolenmeldungen der KAT-DLL beim Start nicht unterdrücken",
    "CSV log (time, KAT values, standing, output) for troubleshooting": "CSV-Log (Zeit, KAT-Werte, Stehen, Ausgabe) für die Fehlersuche",
    "ERROR: {e}": "FEHLER: {e}",
    "WARNING: vJoy device has only {n} buttons, sprint button {btn} has no effect.": "WARNUNG: vJoy-Gerät hat nur {n} Tasten, Sprint-Taste {btn} wirkt nicht.",
    "Waiting for KAT Gateway / treadmill (max. {s} s) ...": "Warte auf KAT Gateway / Laufband (max. {s} s) ...",
    "WARNING: Gateway/treadmill not ready after 15 s. Is Gateway running, are the sensors awake? "
    "The bridge keeps running and waits.": "WARNUNG: Gateway/Laufband nach 15 s nicht bereit. Läuft Gateway, sind die Sensoren geweckt? "
    "Die Bridge läuft trotzdem weiter und wartet.",
    "NOTE: --heading on is ignored with --backend openxr (the layer handles direction).": "HINWEIS: --heading on wird mit --backend openxr ignoriert (die Richtung macht der Layer).",
    "openxr: hold both thumbstick clicks for 1 s to turn walking off and on in VR (the controllers vibrate; "
    "turning on also recenters)": "openxr: beide Stick-Klicks 1 s halten schaltet das Gehen in VR aus und an (die Controller vibrieren; "
    "Einschalten richtet auch neu aus)",
    "Bridge running. Ctrl+C quits. Waiting for treadmill ...": "Bridge läuft. Strg+C beendet. Warte auf Laufband ...",
    "Treadmill connected: {name}": "Laufband verbunden: {name}",
    "Treadmill NOT connected (Gateway started? Sensors paired?)": "Laufband NICHT verbunden (Gateway gestartet? Sensoren gekoppelt?)",
    "Direction recentered (yaw {yaw:+.1f}).": "Richtung neu ausgerichtet (Yaw {yaw:+.1f}).",
    "yes": "ja",
    "no": "nein",
    "Quitting ...": "Beende ...",
    # katbridge.runner
    "'vgamepad' is missing. Install with: pip install vgamepad  (or use --dry-run)": "'vgamepad' fehlt. Installieren mit: pip install vgamepad  (oder --dry-run nutzen)",
    "Cannot create virtual gamepad: {e}\nIs ViGEmBus installed?": "Virtuelles Gamepad nicht erzeugbar: {e}\nIst ViGEmBus installiert?",
    "Restarting the bridge for the new settings ...": "Starte die Bridge für die neuen Einstellungen neu ...",
    "Setting not applied: {e}": "Einstellung nicht übernommen: {e}",
    # gui.py
    "Walking": "Gehen",
    "VR (OpenXR)": "VR (OpenXR)",
    "Turning": "Drehen",
    "vJoy": "vJoy",
    "Advanced": "Erweitert",
    "on": "an",
    "off": "aus",
    "Speed for full deflection (m/s)": "Geschwindigkeit für vollen Ausschlag (m/s)",
    "Dead zone (m/s)": "Totzone (m/s)",
    "Curve (1 = linear, lower = livelier when walking slowly)": "Kurve (1 = linear, kleiner = lebhafter bei langsamem Gehen)",
    "Smoothing (s)": "Glättung (s)",
    "Release time when stopping (s)": "Auslaufzeit beim Anhalten (s)",
    "Standing detection": "Stillstandserkennung",
    "motion type or feet": "Bewegungsart oder Füße",
    "motion type": "Bewegungsart",
    "both feet still": "beide Füße ruhig",
    "Standing time before stopping (s)": "Stehzeit bis zum Anhalten (s)",
    "Sideways gain": "Verstärkung seitlich",
    "Sideways filter (ratio to forward)": "Seitenfilter (Verhältnis zu vorwärts)",
    "Sideways dead zone (m/s)": "Totzone seitlich (m/s)",
    "Sprint button (gamepad)": "Sprint-Taste (Gamepad)",
    "Sprint above deflection": "Sprint ab Ausschlag",
    "Sprint ends below deflection": "Sprint endet unter Ausschlag",
    "Stick for walking": "Stick für das Gehen",
    "left": "links",
    "right": "rechts",
    "Walking direction": "Laufrichtung",
    "where the body points": "wohin der Körper zeigt",
    "where you look": "wohin du schaust",
    "Output": "Ausgabe",
    "thumbstick (recommended)": "Thumbstick (empfohlen)",
    "shift play space (no collisions)": "Spielraum verschieben (keine Kollisionen)",
    "Play space speed (m/s)": "Tempo beim Spielraum-Verschieben (m/s)",
    "Hip sway dead band (degrees)": "Totband für Hüftschwung (Grad)",
    "Direction smoothing (s)": "Glättung der Richtung (s)",
    "Alignment trimming while walking (s, 0 = off)": "Nachführen der Ausrichtung beim Gehen (s, 0 = aus)",
    "KAT turn direction": "Drehrichtung des KAT",
    "normal": "normal",
    "inverted": "umgekehrt",
    "detect automatically": "automatisch erkennen",
    "Report thumb on stick while walking": "Beim Gehen „Daumen auf dem Stick“ melden",
    "In VR: hold both stick clicks for 1 s = walking off/on": "In VR: beide Stick-Klicks 1 s halten = Gehen aus/an",
    "Body turn to rotation axis": "Körperdrehung auf Drehachse",
    "turn speed": "Drehgeschwindigkeit",
    "deviation from start": "Abweichung von der Startrichtung",
    "Rotation gain": "Verstärkung der Drehung",
    "Turn speed for full deflection (deg/s)": "Drehtempo für vollen Ausschlag (Grad/s)",
    "Turn dead zone (deg/s)": "Totzone der Drehung (Grad/s)",
    "Invert rotation": "Drehrichtung umkehren",
    "Rotate walking by body angle (headset is only a camera)": "Laufrichtung um den Körperwinkel drehen (Headset ist nur Kamera)",
    "Invert that rotation": "Diese Drehung umkehren",
    "vJoy device": "vJoy-Gerät",
    "Sprint button (0 = none)": "Sprint-Taste (0 = keine)",
    "Invert Y": "Y umdrehen",
    "vJoyInterface.dll (empty = standard locations)": "vJoyInterface.dll (leer = Standardorte)",
    "KAT SDK DLL": "KAT-SDK-DLL",
    "Treadmill serial number (empty = first device)": "Seriennummer des Laufbands (leer = erstes Gerät)",
    "Poll rate (Hz)": "Abfragerate (Hz)",
    "CSV log for troubleshooting (empty = off)": "CSV-Log zur Fehlersuche (leer = aus)",
    "Dry run: no virtual device, only the live view": "Probelauf: kein virtuelles Gerät, nur die Live-Anzeige",
    "Xbox 360 gamepad (ViGEm)": "Xbox-360-Gamepad (ViGEm)",
    "vJoy joystick": "vJoy-Joystick",
    "VR controllers (OpenXR layer)": "VR-Controller (OpenXR-Layer)",
    "starting ...": "startet ...",
    "running": "läuft",
    "stopped": "gestoppt",
    "error": "Fehler",
    "Start": "Start",
    "Stop": "Stopp",
    "Output:": "Ausgabe:",
    "Profile:": "Profil:",
    "New ...": "Neu ...",
    "Delete": "Löschen",
    "Reset to defaults": "Auf Standard zurücksetzen",
    "Start the bridge when the app opens": "Bridge beim Öffnen der App starten",
    "Live": "Live",
    "Recenter direction": "Richtung neu ausrichten",
    "Messages": "Meldungen",
    "Cannot save settings: {e}": "Einstellungen nicht speicherbar: {e}",
    "New profile": "Neues Profil",
    "Name of the new profile (copy of the current one):": "Name des neuen Profils (Kopie des aktuellen):",
    "Delete profile": "Profil löschen",
    'Delete profile "{name}"?': "Profil „{name}“ löschen?",
    "Treadmill not connected": "Laufband nicht verbunden",
    "Speed: sideways {x:+.2f}, forward {z:+.2f} m/s": "Tempo: seitlich {x:+.2f}, vorwärts {z:+.2f} m/s",
    "Stick: x {x:+.2f}, y {y:+.2f}": "Stick: x {x:+.2f}, y {y:+.2f}",
    "Body angle: {yaw:+.0f} degrees": "Körperwinkel: {yaw:+.0f} Grad",
    "Standing: {stop}   Sprint: {sprint}": "Steht: {stop}   Sprint: {sprint}",
    "Press Start to run the bridge.": "Start drücken, um die Bridge zu starten.",
    # probe.py
    "Check that the KAT SDK DLL delivers treadmill data (no virtual device needed). "
    "Requires KAT Gateway running and the sensors connected.": "Prüft, ob die KAT-SDK-DLL Daten vom Laufband liefert (ohne virtuelles Gerät). "
    "Voraussetzung: KAT Gateway läuft, Sensoren sind verbunden.",
    "Lines per second": "Ausgaben pro Sekunde",
    "Print the 250 raw bytes as hex once": "Einmalig die 250 Rohbytes als Hex ausgeben",
    "No device. Is KAT Gateway running, are the sensors paired and awake?": "Kein Gerät. Läuft KAT Gateway, sind die Sensoren gekoppelt und geweckt?",
    "(no name)": "(kein Name)",
    # statistics (bridge.py, gui.py, katbridge.runner)
    "Name under which the walking statistics are stored, for example the game": "Name, unter dem die Laufstatistik gespeichert wird, z. B. das Spiel",
    "Do not store walking statistics": "Keine Laufstatistik speichern",
    "Body weight in kg for the energy estimate (default: the desktop app's setting)": "Körpergewicht in kg für die Kalorienschätzung (Standard: Einstellung der Desktop-App)",
    "Correction factor for the distance (default: the desktop app's setting)": "Korrekturfaktor für die Strecke (Standard: Einstellung der Desktop-App)",
    "Show the stored walking statistics and quit": "Gespeicherte Laufstatistik anzeigen und beenden",
    "{steps} steps, {distance}, {time} walking, about {kcal:.0f} kcal": "{steps} Schritte, {distance}, {time} Gehzeit, etwa {kcal:.0f} kcal",
    "No walking statistics stored yet.": "Noch keine Laufstatistik gespeichert.",
    "{name} ({n} sessions): {summary}": "{name} ({n} Sitzungen): {summary}",
    "This session: {summary}": "Diese Sitzung: {summary}",
    "Cannot save statistics: {e}": "Statistik kann nicht gespeichert werden: {e}",
    "This session": "Diese Sitzung",
    "Statistics": "Statistik",
    "Body weight (kg, for the energy estimate)": "Körpergewicht (kg, für die Kalorienschätzung)",
    "Distance factor (KAT Gateway's distance / this distance)": "Streckenfaktor (Strecke in KAT Gateway / Strecke hier)",
    "Profile": "Profil",
    "Sessions": "Sitzungen",
    "Walking time": "Gehzeit",
    "Steps": "Schritte",
    "Distance": "Strecke",
    "kcal": "kcal",
    "Steps: {n}": "Schritte: {n}",
    "Distance: {distance}": "Strecke: {distance}",
    "Walking time: {time}": "Gehzeit: {time}",
    "Energy: about {kcal:.0f} kcal": "Energie: etwa {kcal:.0f} kcal",
    # katbridge.sdk
    "The KAT SDK DLL only runs on Windows.": "Die KAT-SDK-DLL läuft nur unter Windows.",
    "64-bit Python is required (the DLL is x64).": "Es wird 64-bit-Python benötigt (die DLL ist x64).",
    "DLL not found: {path}\nExtract it from the .unitypackage with tools/extract_dll.py.": "DLL nicht gefunden: {path}\nMit tools/extract_dll.py aus dem .unitypackage extrahieren.",
    "Cannot load DLL: {e}\nThe Microsoft Visual C++ Redistributable 2015-2022 (x64) may be missing.": "DLL konnte nicht geladen werden: {e}\nEvtl. fehlt die Microsoft Visual C++ Redistributable "
    "2015-2022 (x64).",
    # katbridge.xrlayer
    "Cannot create mutex (error {code}).": "Mutex nicht erzeugbar (Fehler {code}).",
    "A bridge with --backend openxr is already running. Quit it first.": "Es läuft schon eine Bridge mit --backend openxr. Erst diese beenden.",
    "The OpenXR layer is only available on Windows.": "Den OpenXR-Layer gibt es nur unter Windows.",
    # katbridge.vjoy
    "vJoy only runs on Windows.": "vJoy läuft nur unter Windows.",
    "vJoyInterface.dll not found. Install vJoy or pass --vjoy-dll / VJOY_DLL.": "vJoyInterface.dll nicht gefunden. vJoy installieren oder --vjoy-dll / VJOY_DLL angeben.",
    "Cannot load vJoyInterface.dll: {e}": "vJoyInterface.dll konnte nicht geladen werden: {e}",
    "vJoy driver is not enabled (Configure vJoy / vJoy installation).": "vJoy-Treiber ist nicht aktiv (Configure vJoy / vJoy-Installation prüfen).",
    "vJoy device {id} is not available (status {status}): {hint}": "vJoy-Gerät {id} ist nicht verfügbar (Status {status}): {hint}",
    "in use by another program": "von einem anderen Programm belegt",
    "not configured (Configure vJoy)": "nicht eingerichtet (Configure vJoy)",
    "unknown": "unbekannt",
    "Cannot acquire vJoy device {id}.": "vJoy-Gerät {id} konnte nicht belegt werden.",
    "vJoy device {id} has no axis {axis}. Enable it in Configure vJoy.": "vJoy-Gerät {id} hat keine Achse {axis}. In Configure vJoy aktivieren.",
    # tools
    "Check a vJoy device without the treadmill.": "vJoy-Gerät ohne Laufband prüfen.",
    "Repeat until Ctrl+C": "Bis Strg+C wiederholen",
    "X axis sweeps left -> right ...": "X-Achse fährt links -> rechts ...",
    "Y axis sweeps forward -> backward ...": "Y-Achse fährt vorwärts -> rückwärts ...",
    "Circle ...": "Kreis ...",
    "Button 1 for one second ...": "Taste 1 für eine Sekunde ...",
    "No buttons configured.": "Keine Tasten eingerichtet.",
    "vJoy device {id}: axes X/Y present, maximum {max}, buttons {n}": "vJoy-Gerät {id}: Achsen X/Y vorhanden, Maximum {max}, Tasten {n}",
    "Looping, Ctrl+C quits.": "Schleife läuft, Strg+C beendet.",
    "Cancelled.": "Abgebrochen.",
    "Done, device released.": "Fertig, Gerät freigegeben.",
    "Usage: python tools/extract_dll.py <path-to.unitypackage> [target folder=lib]": "Aufruf: python tools/extract_dll.py <pfad-zum.unitypackage> [zielordner=lib]",
    "KATSDKWarpper.dll not found in the package.": "KATSDKWarpper.dll im Paket nicht gefunden.",
    "Written: {path} ({size} bytes)": "Geschrieben: {path} ({size} Byte)",
}
# fmt: on

LANGS = {"de": DE}


def _windows_ui_language():
    try:
        import ctypes

        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return locale.windows_locale.get(lcid, "")
    except Exception:  # noqa: BLE001 (only a guess of the language)
        return ""


def detect_language():
    lang = os.environ.get("KATBRIDGE_LANG", "")
    if not lang and sys.platform == "win32":
        lang = _windows_ui_language()
    if not lang:
        lang = locale.getlocale()[0] or os.environ.get("LANG", "")
    return lang.lower()[:2]


_table = LANGS.get(detect_language(), {})


def _(text):
    return _table.get(text, text)
