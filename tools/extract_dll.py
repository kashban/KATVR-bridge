"""Extracts KATSDKWarpper.dll from the downloaded KAT SDK (.unitypackage = tar.gz).

python tools/extract_dll.py <path-to.unitypackage> [target folder=lib]
"""

import os
import sys
import tarfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from katbridge.i18n import _

WANTED = "Assets/KAT/SDK/Plugin/Win64/KATSDKWarpper.dll"


def read_member(tf, member):
    f = tf.extractfile(member)
    if f is None:
        raise ValueError(f"not a file in the package: {member}")
    return f.read()


def main():
    if len(sys.argv) < 2:
        sys.exit(_("Usage: python tools/extract_dll.py <path-to.unitypackage> [target folder=lib]"))
    pkg = sys.argv[1]
    out_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), "..", "lib")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "KATSDKWarpper.dll")

    with tarfile.open(pkg, "r:gz") as tf:
        guid = None
        for m in tf:
            if not (m.name.endswith("/pathname") and m.isfile() and m.size < 1024):
                continue
            if read_member(tf, m).decode("utf-8", "replace").splitlines()[0].strip() == WANTED:
                guid = m.name.split("/")[0]
                break
        if guid is None:
            sys.exit(_("KATSDKWarpper.dll not found in the package."))
        data = read_member(tf, f"{guid}/asset")

    with open(out, "wb") as f:
        f.write(data)
    print(_("Written: {path} ({size} bytes)").format(path=os.path.abspath(out), size=len(data)))


if __name__ == "__main__":
    main()
