"""Checks vJoy without the treadmill: sweeps X and Y slowly and presses button 1.

Keep 'Monitor vJoy' or 'joy.cpl' (Game Controllers -> Properties) open meanwhile.
    python tools/vjoy_test.py [--id 1] [--dll PATH] [--loop]

--loop repeats the movement until Ctrl+C so you can watch the test window at leisure.
"""

import argparse
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from katbridge.i18n import _  # noqa: E402
from katbridge.vjoy import VJoyDevice, VJoyError  # noqa: E402


def run_once(dev):
    print(_("X axis sweeps left -> right ..."))
    for i in range(101):
        dev.set_axes(-1 + i / 50.0, 0.0)
        time.sleep(0.02)
    print(_("Y axis sweeps forward -> backward ..."))
    for i in range(101):
        dev.set_axes(0.0, 1 - i / 50.0)
        time.sleep(0.02)
    print(_("Circle ..."))
    for i in range(200):
        a = i / 200 * 2 * math.pi
        dev.set_axes(math.sin(a), math.cos(a))
        time.sleep(0.01)
    if dev.buttons >= 1:
        print(_("Button 1 for one second ..."))
        dev.set_button(1, True)
        time.sleep(1.0)
        dev.set_button(1, False)
    else:
        print(_("No buttons configured."))


def main():
    ap = argparse.ArgumentParser(description=_("Check a vJoy device without the treadmill."))
    ap.add_argument("--id", type=int, default=1, help=_("vJoy device number"))
    ap.add_argument("--dll", default=None, help=_("Path to vJoyInterface.dll (default: standard locations)"))
    ap.add_argument("--loop", action="store_true", help=_("Repeat until Ctrl+C"))
    args = ap.parse_args()
    try:
        dev = VJoyDevice(args.id, args.dll)
    except VJoyError as e:
        sys.exit(_("ERROR: {e}").format(e=e))
    print(
        _("vJoy device {id}: axes X/Y present, maximum {max}, buttons {n}").format(
            id=dev.id, max=dev.axis_max, n=dev.buttons
        )
    )
    if args.loop:
        print(_("Looping, Ctrl+C quits."))
    try:
        while True:
            run_once(dev)
            if not args.loop:
                break
    except KeyboardInterrupt:
        print("\n" + _("Cancelled."))
    finally:
        dev.close()
    print(_("Done, device released."))


if __name__ == "__main__":
    main()
