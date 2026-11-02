"""User-facing messages in the language of the system.

Source strings are English; other languages map the English text to a translation. Unknown
languages and missing entries fall back to English. Override with KATBRIDGE_LANG=en|de.

    from katbridge.i18n import _
    print(_("Treadmill connected: {name}").format(name=name))
"""
import locale
import os
import sys

DE = {
    # bridge.py
    "Send KAT walking data to games as a virtual gamepad, vJoy joystick or OpenXR thumbstick.":
        "KAT-Laufdaten als virtuelles Gamepad, vJoy-Joystick oder OpenXR-Thumbstick an Spiele geben.",
    "Path to KATSDKWarpper.dll": "Pfad zu KATSDKWarpper.dll",
    "Treadmill serial number; empty = first device": "Seriennummer des Laufbands; leer = erstes Gerät",
    "Do not create a virtual device, only show the values": "Kein virtuelles Gerät erzeugen, nur Werte anzeigen",
    "vigem = virtual Xbox 360 pad (XInput), vjoy = DirectInput joystick, "
    "openxr = VR controller thumbstick via the OpenXR layer (openxr-layer/)":
        "vigem = virtuelles Xbox-360-Pad (XInput), vjoy = DirectInput-Joystick, "
        "openxr = Thumbstick der VR-Controller über den OpenXR-Layer (openxr-layer/)",
    "openxr: body = walk where the body points, head = walk where you look":
        "openxr: body = Laufrichtung folgt dem Körper, head = dem Blick",
    "openxr: stick that receives walking. Walkabout puts the putter in the hand whose stick is used":
        "openxr: Stick, auf den die Laufbewegung geht. Walkabout legt den Schläger in die Hand mit Stickeingabe",
    "openxr: seconds over which the body-to-head alignment is trimmed while walking (0 = off)":
        "openxr: Sekunden, in denen die Körper-Kopf-Ausrichtung beim Gehen nachgeführt wird (0 = aus)",
    "openxr: direction of KAT yaw (measured on a C2+E: normal); auto detects it from joint head/body turns":
        "openxr: Drehsinn des KAT-Yaw (am C2+E gemessen: normal); auto erkennt ihn aus gemeinsamen "
        "Kopf-/Körperdrehungen",
    "openxr: degrees; smaller body-to-head angles (hip sway) barely steer, full effect at twice the value":
        "openxr: Grad; kleinere Körper-Kopf-Winkel (Hüftschwung) lenken kaum, ab dem Doppelten voll",
    "openxr: smoothing of the body-to-head angle in s (0 = off)":
        "openxr: Glättung des Körper-Kopf-Winkels in s (0 = aus)",
    "openxr: stick = move the thumbstick, space = shift the play space (the game sees real walking, "
    "no controller input; games usually do not collide this movement)":
        "openxr: stick = Thumbstick bewegen, space = Spielraum verschieben (das Spiel sieht echtes Gehen, "
        "keine Controller-Eingabe; Spiele kollidieren diese Bewegung meist nicht)",
    "openxr space: walking speed in the game (m/s) at full deflection":
        "openxr space: Gehgeschwindigkeit im Spiel (m/s) bei vollem Ausschlag",
    "openxr: also report 'thumb on stick' while walking, like real stick use":
        "openxr: beim Gehen auch 'Daumen auf dem Stick' melden, wie bei echter Stickbedienung",
    "vJoy device number": "vJoy-Gerätenummer",
    "Path to vJoyInterface.dll (default: standard locations)": "Pfad zu vJoyInterface.dll (sonst Standardpfade)",
    "vJoy button for sprint (0 = none)": "vJoy-Taste für Sprint (0 = keine)",
    "Invert Y (default like a real stick: forward = low axis value)":
        "Y umdrehen (Standard wie echter Stick: vorwärts = kleiner Achsenwert)",
    "Invert X (sideways)": "X (seitlich) umdrehen",
    "Poll rate in Hz": "Abfragefrequenz in Hz",
    "Speed (m/s) for full stick deflection (default {d}, openxr 3.0)":
        "Geschwindigkeit (m/s) für vollen Stickausschlag (Standard {d}, openxr 3.0)",
    "Dead zone in m/s (default {d}, openxr 0.2)": "Totzone in m/s (Standard {d}, openxr 0.2)",
    "Curve, 1 = linear, <1 = more deflection when walking slowly (default {d}, openxr 0.6)":
        "Kurvenform, 1 = linear, <1 = mehr Ausschlag bei langsamem Gehen (Standard {d}, openxr 0.6)",
    "Smoothing time constant in s, 0 = off (default 0.25, openxr 0.12). The KAT signal is stair-shaped; "
    "smaller = more direct, larger = calmer":
        "Glättung (Zeitkonstante in s), 0 = aus (Standard 0.25, openxr 0.12). Das KAT-Signal ist "
        "treppenförmig; kleiner = direkter, größer = ruhiger",
    "Gain for sideways movement (0 = off)": "Faktor für seitliche Bewegung (0 = aus)",
    "Sideways values only count if |x| >= ratio*|z| (suppresses spikes while walking; 0 = off)":
        "Seitliche Werte zählen nur, wenn |x| >= ratio*|z| (unterdrückt Ausreißer beim Gehen; 0 = aus)",
    "Sideways values below this (m/s) are ignored": "Seitliche Werte darunter (m/s) werden ignoriert",
    "Button held while walking fast": "Taste, die bei schnellem Gehen gedrückt wird",
    "Sprint starts above this stick deflection": "Sprint beginnt ab diesem Stickausschlag",
    "Sprint ends below this stick deflection": "Sprint endet unter diesem Stickausschlag",
    "Rotate the walk direction by the body angle (for games where the headset is only a camera). "
    "Press R in the console to recenter (now = forward)":
        "Bewegungsrichtung um den Körperwinkel drehen (für Spiele, in denen das Headset nur Kamera ist). "
        "Taste R in der Konsole richtet neu aus (jetzt = vorwärts)",
    "Invert the direction of --heading": "Drehsinn von --heading umkehren",
    "Body turn -> rotation axis (vJoy: Rx, ViGEm: right stick X). rate = turn speed, "
    "offset = deviation from the start direction, off = disabled":
        "Körperdrehung -> Drehachse (vJoy: Rx, ViGEm: rechter Stick X). rate = Drehgeschwindigkeit, "
        "offset = Abweichung von der Startrichtung, off = aus",
    "Gain for the rotation axis": "Faktor für die Drehachse",
    "Degrees/s for full deflection (rate)": "Grad/s für vollen Ausschlag (rate)",
    "Degrees/s below which there is no rotation (rate)": "Grad/s, darunter keine Drehung (rate)",
    "Invert the rotation direction": "Drehrichtung umkehren",
    "Standing detection: motion = motionType static, feet = both feet still, auto = either":
        "Stehen-Erkennung: motion = motionType static, feet = beide Füße ruhig, auto = eins von beiden",
    "Seconds of standing before movement goes to 0": "Sekunden Stehen, bevor die Bewegung auf 0 geht",
    "Time constant (s) when releasing / standing": "Zeitkonstante (s) beim Zurücknehmen/Stehen",
    "Do not hide the KAT DLL's console messages at startup":
        "Konsolenmeldungen der KAT-DLL beim Start nicht unterdrücken",
    "CSV log (time, KAT values, standing, output) for troubleshooting":
        "CSV-Log (Zeit, KAT-Werte, Stehen, Ausgabe) für die Fehlersuche",
    "ERROR: {e}": "FEHLER: {e}",
    "WARNING: vJoy device has only {n} buttons, sprint button {btn} has no effect.":
        "WARNUNG: vJoy-Gerät hat nur {n} Tasten, Sprint-Taste {btn} wirkt nicht.",
    "Waiting for KAT Gateway / treadmill (max. {s} s) ...": "Warte auf KAT Gateway / Laufband (max. {s} s) ...",
    "WARNING: Gateway/treadmill not ready after 15 s. Is Gateway running, are the sensors awake? "
    "The bridge keeps running and waits.":
        "WARNUNG: Gateway/Laufband nach 15 s nicht bereit. Läuft Gateway, sind die Sensoren geweckt? "
        "Die Bridge läuft trotzdem weiter und wartet.",
    "NOTE: --heading on is ignored with --backend openxr (the layer handles direction).":
        "HINWEIS: --heading on wird mit --backend openxr ignoriert (die Richtung macht der Layer).",
    "ERROR: 'vgamepad' is missing. Install with: pip install vgamepad  (or use --dry-run)":
        "FEHLER: 'vgamepad' fehlt. Installieren mit: pip install vgamepad  (oder --dry-run nutzen)",
    "ERROR: Cannot create virtual gamepad: {e}\nIs ViGEmBus installed?":
        "FEHLER: Virtuelles Gamepad nicht erzeugbar: {e}\nIst ViGEmBus installiert?",
    "Bridge running. Ctrl+C quits. Waiting for treadmill ...":
        "Bridge läuft. Strg+C beendet. Warte auf Laufband ...",
    "Treadmill connected: {name}": "Laufband verbunden: {name}",
    "Treadmill NOT connected (Gateway started? Sensors paired?)":
        "Laufband NICHT verbunden (Gateway gestartet? Sensoren gekoppelt?)",
    "Direction recentered (yaw {yaw:+.1f}).": "Richtung neu ausgerichtet (Yaw {yaw:+.1f}).",
    "yes": "ja",
    "no": "nein",
    "Quitting ...": "Beende ...",
    # probe.py
    "Check that the KAT SDK DLL delivers treadmill data (no virtual device needed). "
    "Requires KAT Gateway running and the sensors connected.":
        "Prüft, ob die KAT-SDK-DLL Daten vom Laufband liefert (ohne virtuelles Gerät). "
        "Voraussetzung: KAT Gateway läuft, Sensoren sind verbunden.",
    "Lines per second": "Ausgaben pro Sekunde",
    "Print the 250 raw bytes as hex once": "Einmalig die 250 Rohbytes als Hex ausgeben",
    "No device. Is KAT Gateway running, are the sensors paired and awake?":
        "Kein Gerät. Läuft KAT Gateway, sind die Sensoren gekoppelt und geweckt?",
    "(no name)": "(kein Name)",
    # katbridge.sdk
    "The KAT SDK DLL only runs on Windows.": "Die KAT-SDK-DLL läuft nur unter Windows.",
    "64-bit Python is required (the DLL is x64).": "Es wird 64-bit-Python benötigt (die DLL ist x64).",
    "DLL not found: {path}\nExtract it from the .unitypackage with tools/extract_dll.py.":
        "DLL nicht gefunden: {path}\nMit tools/extract_dll.py aus dem .unitypackage extrahieren.",
    "Cannot load DLL: {e}\nThe Microsoft Visual C++ Redistributable 2015-2022 (x64) may be missing.":
        "DLL konnte nicht geladen werden: {e}\nEvtl. fehlt die Microsoft Visual C++ Redistributable "
        "2015-2022 (x64).",
    # katbridge.xrlayer
    "Cannot create mutex (error {code}).": "Mutex nicht erzeugbar (Fehler {code}).",
    "A bridge with --backend openxr is already running. Quit it first.":
        "Es läuft schon eine Bridge mit --backend openxr. Erst diese beenden.",
    "The OpenXR layer is only available on Windows.": "Den OpenXR-Layer gibt es nur unter Windows.",
    # katbridge.vjoy
    "vJoy only runs on Windows.": "vJoy läuft nur unter Windows.",
    "vJoyInterface.dll not found. Install vJoy or pass --vjoy-dll / VJOY_DLL.":
        "vJoyInterface.dll nicht gefunden. vJoy installieren oder --vjoy-dll / VJOY_DLL angeben.",
    "Cannot load vJoyInterface.dll: {e}": "vJoyInterface.dll konnte nicht geladen werden: {e}",
    "vJoy driver is not enabled (Configure vJoy / vJoy installation).":
        "vJoy-Treiber ist nicht aktiv (Configure vJoy / vJoy-Installation prüfen).",
    "vJoy device {id} is not available (status {status}): {hint}":
        "vJoy-Gerät {id} ist nicht verfügbar (Status {status}): {hint}",
    "in use by another program": "von einem anderen Programm belegt",
    "not configured (Configure vJoy)": "nicht eingerichtet (Configure vJoy)",
    "unknown": "unbekannt",
    "Cannot acquire vJoy device {id}.": "vJoy-Gerät {id} konnte nicht belegt werden.",
    "vJoy device {id} has no axis {axis}. Enable it in Configure vJoy.":
        "vJoy-Gerät {id} hat keine Achse {axis}. In Configure vJoy aktivieren.",
    # tools
    "Check a vJoy device without the treadmill.": "vJoy-Gerät ohne Laufband prüfen.",
    "Repeat until Ctrl+C": "Bis Strg+C wiederholen",
    "X axis sweeps left -> right ...": "X-Achse fährt links -> rechts ...",
    "Y axis sweeps forward -> backward ...": "Y-Achse fährt vorwärts -> rückwärts ...",
    "Circle ...": "Kreis ...",
    "Button 1 for one second ...": "Taste 1 für eine Sekunde ...",
    "No buttons configured.": "Keine Tasten eingerichtet.",
    "vJoy device {id}: axes X/Y present, maximum {max}, buttons {n}":
        "vJoy-Gerät {id}: Achsen X/Y vorhanden, Maximum {max}, Tasten {n}",
    "Looping, Ctrl+C quits.": "Schleife läuft, Strg+C beendet.",
    "Cancelled.": "Abgebrochen.",
    "Done, device released.": "Fertig, Gerät freigegeben.",
    "Usage: python tools/extract_dll.py <path-to.unitypackage> [target folder=lib]":
        "Aufruf: python tools/extract_dll.py <pfad-zum.unitypackage> [zielordner=lib]",
    "KATSDKWarpper.dll not found in the package.": "KATSDKWarpper.dll im Paket nicht gefunden.",
    "Written: {path} ({size} bytes)": "Geschrieben: {path} ({size} Byte)",
}

LANGS = {"de": DE}


def _windows_ui_language():
    try:
        import ctypes
        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return locale.windows_locale.get(lcid, "")
    except Exception:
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
