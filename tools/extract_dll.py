"""Extracts KATSDKWarpper.dll from the downloaded KAT SDK (.unitypackage = tar.gz).

    python tools/extract_dll.py <path-to.unitypackage> [target folder=lib]
"""
import os
import sys
import tarfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from katbridge.i18n import _  # noqa: E402

WANTED = "Assets/KAT/SDK/Plugin/Win64/KATSDKWarpper.dll"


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
            if m.name.endswith("/pathname") and m.isfile() and m.size < 1024:
                if tf.extractfile(m).read().decode("utf-8", "replace").splitlines()[0].strip() == WANTED:
                    guid = m.name.split("/")[0]
                    break
        if guid is None:
            sys.exit(_("KATSDKWarpper.dll not found in the package."))
        data = tf.extractfile(f"{guid}/asset").read()

    with open(out, "wb") as f:
        f.write(data)
    print(_("Written: {path} ({size} bytes)").format(path=os.path.abspath(out), size=len(data)))


if __name__ == "__main__":
    main()
