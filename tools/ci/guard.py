"""What must never be in this repository, checked by the pipeline (and by hand: python tools/ci/guard.py):

  - the KAT SDK, builds and packages (releases carry the layer DLL), logs and recordings (device serial numbers):
    by the file's ending, in the files of now and with --history in all commits
  - large files
  - private data in a text: a path into a user's folder, an address of a home network, a mail address

python tools/ci/guard.py [--history]     exit code 1 with the list of what was found
"""

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# endings of the KAT SDK (proprietary), of builds and packages, of logs and recordings
ASSETS = (".unitypackage", ".dll", ".exe", ".lib", ".pdb", ".msi", ".zip", ".7z", ".log", ".csv")
MAX_BYTES = 1024 * 1024
MAILS_ALLOWED = ("noreply@anthropic.com", "git@github.com")
PRIVATE = [
    (
        "a path into a user's folder",
        re.compile(
            r"(?i)(?:(?:[a-z]:[\\/]+|/[a-z]/)users[\\/]+|/home/)(?!public\b|you\b|name\b|user\b|runner\b)[\w.-]+"
        ),
    ),
    (
        "an address of a private network",
        re.compile(r"(?<![\d.])(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\d.])"),
    ),
    ("a mail address", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", re.IGNORECASE)),
]


def asset(path):
    """the ending that makes the file one that may not be here, or None"""
    p = path.lower()
    for e in ASSETS:
        if p.endswith(e):
            return e
    return None


def check_names(files):
    """files: (path, bytes or None for one of history) -> findings (path, what)"""
    found = []
    for path, size in files:
        e = asset(path)
        if e:
            found.append((path, f"a {e} file"))
        elif size is not None and size > MAX_BYTES:
            found.append((path, f"{size / MAX_BYTES:.1f} MB - more than {MAX_BYTES // (1024 * 1024)} MB"))
    return found


def check_text(path, text):
    """-> findings (path:line, what) of private data in a text"""
    found = []
    for n, line in enumerate(text.split("\n"), 1):
        for what, rx in PRIVATE:
            for m in rx.finditer(line):
                if m.group(0).lower() in MAILS_ALLOWED:
                    continue
                found.append((f"{path}:{n}", f"{what}: {m.group(0)}"))
    return found


def git(*args):
    return subprocess.run(("git", *args), cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8", "replace")


def tracked():
    return [p for p in git("ls-files", "-z").split("\0") if p]


def history_names():
    """every path a commit of any branch or tag ever held"""
    return sorted({p for p in git("log", "--all", "--format=", "--name-only", "-z").split("\0") if p.strip()})


def scan(history=False):
    paths = tracked()
    found = check_names(
        [(p, os.path.getsize(os.path.join(ROOT, p))) for p in paths if os.path.exists(os.path.join(ROOT, p))]
    )
    for p in paths:
        try:
            with open(os.path.join(ROOT, p), encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):  # no text: a picture
            continue
        found += check_text(p, text)
    if history:
        now = set(paths)
        found += [
            (p + " (in history)", what) for p, what in check_names([(p, None) for p in history_names() if p not in now])
        ]
    return found


def main(argv):
    found = scan("--history" in argv)
    for where, what in found:
        print(f"{where}  {what}")
    print(f"guard: {len(found)} found")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
