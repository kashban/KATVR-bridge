"""Checks that every _("...") string in the Python sources has a translation in each language table.

python tools/check_i18n.py      # exit code 1 if entries are missing
"""

import ast
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from katbridge.i18n import LANGS  # noqa: E402


def used_strings():
    found: dict[str, str] = {}
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "openxr-layer")]
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), path)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "_"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    found.setdefault(node.args[0].value, os.path.relpath(path, ROOT))
    return found


def main():
    used = used_strings()
    ok = True
    for lang, table in LANGS.items():
        for text, where in sorted(used.items(), key=lambda kv: kv[1]):
            if text not in table:
                print(f"[{lang}] missing ({where}): {text!r}")
                ok = False
        for text in table:
            if text not in used:
                print(f"[{lang}] unused: {text!r}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
