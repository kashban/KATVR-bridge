"""Step 1: checks that the SDK DLL delivers treadmill data (no virtual device needed).

Requires KAT Gateway running and the sensors connected.
"""

import argparse
import os
import sys
import time

from katbridge.i18n import _
from katbridge.sdk import KatSdk, KatSdkError

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(
        description=_(
            "Check that the KAT SDK DLL delivers treadmill data (no virtual device needed). "
            "Requires KAT Gateway running and the sensors connected."
        )
    )
    ap.add_argument(
        "--dll",
        default=os.environ.get("KAT_SDK_DLL", os.path.join(HERE, "lib", "KATSDKWarpper.dll")),
        help=_("Path to KATSDKWarpper.dll"),
    )
    ap.add_argument("--serial", default="", help=_("Treadmill serial number; empty = first device"))
    ap.add_argument("--rate", type=float, default=10.0, help=_("Lines per second"))
    ap.add_argument("--raw", action="store_true", help=_("Print the 250 raw bytes as hex once"))
    args = ap.parse_args()

    try:
        sdk = KatSdk(args.dll)
    except KatSdkError as e:
        sys.exit(_("ERROR: {e}").format(e=e))

    n = sdk.device_count()
    print(f"DeviceCount = {n}")
    for i in range(n):
        d = sdk.device_description(i)
        print(
            f"  [{i}] {d.device.decode(errors='replace')!r} sn={d.serialNumber.decode(errors='replace')!r} "
            f"type={d.deviceType} busy={bool(d.isBusy)} vid=0x{d.vid & 0xFFFF:04x} pid=0x{d.pid & 0xFFFF:04x}"
        )
    if n == 0:
        print(_("No device. Is KAT Gateway running, are the sensors paired and awake?"))

    raw_done = False
    try:
        while True:
            s = sdk.walk_state(args.serial)
            if args.raw and not raw_done:
                print("RAW:", s.raw.hex())
                raw_done = True
            vx, _vy, vz = s.speed
            extra = ""
            if s.extra is not None:
                x = s.extra
                extra = (
                    f" motion={s.motion:<12} Lground={x.isLeftGround} Rground={x.isRightGround}"
                    f" bat(H/L/R)={s.battery[0]:.2f}/{s.battery[1]:.2f}/{s.battery[2]:.2f}"
                )
            print(
                f"{'OK ' if s.connected else '-- '} {s.name or _('(no name)'):<20} "
                f"speed x={vx:+.2f} z={vz:+.2f} m/s  yaw={s.yaw:+7.1f} deg{extra}"
            )
            time.sleep(1.0 / args.rate)
    except KeyboardInterrupt:
        pass
    finally:
        sdk.unload()


if __name__ == "__main__":
    main()
