"""Small mutation tester (no dependencies, works on Windows).

Copies the repository to a temporary folder, changes one operator or constant at a time and runs the tests.
A mutant that no test notices ("survived") points to a gap in the tests.

    python tools/mutate.py python                 # Python modules, unit tests
    python tools/mutate.py cpp                    # OpenXR layer, build.bat test (needs MSVC)
    python tools/mutate.py python --only mapping  # only files whose path contains "mapping"
"""

import argparse
import ast
import copy
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PY_TARGETS = [
    "katbridge/mapping.py",
    "katbridge/turn.py",
    "katbridge/xrlayer.py",
    "katbridge/vjoy.py",
    "katbridge/sdk.py",
    "katbridge/i18n.py",
    "katbridge/config.py",
    "katbridge/runner.py",
]
CPP_TARGET = "openxr-layer/src/layer.cpp"

# ---- Python: AST mutations ----

BINOP_SWAP = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.Mod: ast.Mult,
    ast.Pow: ast.Mult,
    ast.BitAnd: ast.BitOr,
    ast.BitOr: ast.BitAnd,
}
CMP_SWAP = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
}


def _skip(node, parents):
    """Docstrings, strings, logging/print calls and translation tables are not worth mutating."""
    for p in parents:
        if isinstance(p, ast.Call):
            f = p.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if name in ("print", "_", "format", "XrLayerError", "VJoyError", "KatSdkError", "ValueError"):
                return True
        if isinstance(p, ast.Dict) and len(p.keys) > 20:  # translation table
            return True
        if isinstance(p, ast.Assert):
            return True
    return False


def py_mutants(src):
    """Yields (line, description, mutated source)."""
    tree = ast.parse(src)
    sites: list[tuple[Any, list]] = []

    def walk(node, parents):
        for child in ast.iter_child_nodes(node):
            sites.append((child, [*parents, node]))
            walk(child, [*parents, node])

    walk(tree, [])

    for idx, (node, parents) in enumerate(sites):
        if _skip(node, parents):
            continue
        variants = []
        if isinstance(node, ast.BinOp) and type(node.op) in BINOP_SWAP:
            variants.append(("op", type(node.op).__name__ + "->" + BINOP_SWAP[type(node.op)].__name__))
        elif isinstance(node, ast.Compare):
            for i, op in enumerate(node.ops):
                if type(op) in CMP_SWAP:
                    variants.append((f"cmp{i}", type(op).__name__ + "->" + CMP_SWAP[type(op)].__name__))
        elif isinstance(node, ast.BoolOp):
            variants.append(("bool", "and<->or"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
            variants.append(("unary", "drop " + type(node.op).__name__))
        elif (
            isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool)
        ):
            variants.append(("const", f"{node.value!r}->{node.value + 1!r}"))
            if node.value != 0:
                variants.append(("const0", f"{node.value!r}->0"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            variants.append(("bool_const", f"{node.value!r}->{not node.value!r}"))
        elif isinstance(node, ast.If):
            variants.append(("if_true", "if -> always"))
            variants.append(("if_false", "if -> never"))
        for kind, desc in variants:
            t2 = copy.deepcopy(tree)
            n2 = [n for n, _ in _all(t2)][idx]
            if kind == "op":
                n2.op = BINOP_SWAP[type(n2.op)]()
            elif kind.startswith("cmp"):
                i = int(kind[3:])
                n2.ops[i] = CMP_SWAP[type(n2.ops[i])]()
            elif kind == "bool":
                n2.op = ast.Or() if isinstance(n2.op, ast.And) else ast.And()
            elif kind == "unary":
                _replace(t2, n2, n2.operand)
            elif kind == "const":
                n2.value = n2.value + 1
            elif kind == "const0":
                n2.value = 0
            elif kind == "bool_const":
                n2.value = not n2.value
            elif kind == "if_true":
                n2.test = ast.Constant(True)
            elif kind == "if_false":
                n2.test = ast.Constant(False)
            yield node.lineno, desc, ast.unparse(ast.fix_missing_locations(t2))


def _all(tree):
    out = []

    def walk(node):
        for child in ast.iter_child_nodes(node):
            out.append((child, node))
            walk(child)

    walk(tree)
    return out


def _replace(tree, old, new):
    for node in ast.walk(tree):
        for field, value in ast.iter_fields(node):
            if value is old:
                setattr(node, field, new)
                return
            if isinstance(value, list):
                for i, v in enumerate(value):
                    if v is old:
                        value[i] = new
                        return


def run_python(work, timeout):
    r = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        cwd=work,
        capture_output=True,
        timeout=timeout,
    )
    return r.returncode == 0


# ---- C++: token mutations in function bodies ----

CPP_SWAP = [
    ("<=", "<"),
    (">=", ">"),
    ("==", "!="),
    ("!=", "=="),
    ("&&", "||"),
    ("||", "&&"),
    ("<", "<="),
    (">", ">="),
    ("+", "-"),
    ("-", "+"),
    ("*", "/"),
    ("/", "*"),
]
CPP_TOKEN = re.compile(r"<=|>=|==|!=|&&|\|\||->|<<|>>|\+\+|--|\+=|-=|\*=|/=|[<>+\-*/]|\b\d+\.?\d*f?\b")
CPP_SKIP_LINE = re.compile(
    r"^\s*(#|//)|Log\(|LogFrame\(|printf|template|static_cast<|reinterpret_cast<|const_cast<|"
    r'std::|\bfor \(|PFN_|"|\[\d+\]|XR_MAX_PATH_LENGTH|sizeof'
)
CPP_FUNCS = (
    "WrapDeg",
    "ReadShm",
    "HeadYaw",
    "UpdateKat",
    "TAt",
    "SpaceKind",
    "OffsetIn",
    "ShiftLocation",
    "Targets",
    "RecordBinding",
    "Clamp1",
    "MarkChanged",
    "Hook_xrGetActionState",
    "Hook_xrWaitFrame",
    "Hook_xrLocate",
    "Hook_xrEndFrame",
    "Hook_xrDestroyActionSet",
    "Hook_xrCreateAction",
    "Hook_xrSuggestInteractionProfileBindings",
    "GestureUpdate",
    "Vibrate",
    "HasThumbstick",
    "CreateGestureActions",
    "Hook_xrSyncActions",
    "Hook_xrAttachSessionActionSets",
)


def cpp_lines_to_mutate(lines):
    """Line numbers inside the bodies of CPP_FUNCS (brace counting from the function signature)."""
    out, depth, inside = [], 0, False
    for i, line in enumerate(lines):
        if (
            not inside
            and depth == 0
            and any(re.search(rf"\b{f}\w*\(", line) for f in CPP_FUNCS)
            and not line.rstrip().endswith(";")
        ):
            inside = True
        if inside:
            if depth > 0 and not CPP_SKIP_LINE.search(line):
                out.append(i)
            depth += line.count("{") - line.count("}")
            if depth <= 0 and "{" in "".join(lines[max(0, i - 3) : i + 1]) and line.strip().endswith("}"):
                inside, depth = False, 0
    return out


def cpp_mutants(src):
    lines = src.split("\n")
    for i in cpp_lines_to_mutate(lines):
        line = lines[i]
        for m in CPP_TOKEN.finditer(line):
            tok = m.group(0)
            repl = None
            if re.fullmatch(r"\d+\.?\d*f?", tok):
                num = tok.rstrip("f")
                if num in ("0", "0.0", "1", "1.0"):
                    repl = "2" if "." not in num else "2.0"
                else:
                    repl = "0"
                repl += "f" if tok.endswith("f") and "." in repl else ""
                if tok.endswith("f") and "." not in repl:
                    repl += ".0f"
            else:
                repl = dict(CPP_SWAP).get(tok)
            if repl is None:
                continue
            new = line[: m.start()] + repl + line[m.end() :]
            yield i + 1, f"{tok} -> {repl}", "\n".join([*lines[:i], new, *lines[i + 1 :]])


def run_cpp(work, timeout):
    r = subprocess.run(
        ["cmd", "/c", os.path.join(work, "openxr-layer", "build.bat"), "test"],
        cwd=work,
        capture_output=True,
        timeout=timeout,
    )
    out = r.stdout.decode("mbcs", "replace")
    if "error C" in out or "OK: bin" not in out:
        return None  # does not compile: not a valid mutant
    return r.returncode == 0 and "ALL OK" in out


def main():
    ap = argparse.ArgumentParser(description="Mutation testing for kat-bridge")
    ap.add_argument("lang", choices=["python", "cpp"])
    ap.add_argument("--only", default="", help="only target files whose path contains this text")
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    work = tempfile.mkdtemp(prefix="katmut-")
    ignore = shutil.ignore_patterns(".git", "__pycache__", "*.unitypackage", "*.csv", "*.log", "build")
    shutil.copytree(ROOT, os.path.join(work, "repo"), ignore=ignore)
    work = os.path.join(work, "repo")

    run = run_python if args.lang == "python" else run_cpp
    if not run(work, args.timeout):
        sys.exit("Tests fail without mutations; fix them first.")

    targets = [
        t
        for t in (PY_TARGETS if args.lang == "python" else [CPP_TARGET])
        if args.only in t and os.path.exists(os.path.join(ROOT, t))
    ]
    killed = survived = invalid = 0
    survivors = []
    t0 = time.time()
    for target in targets:
        path = os.path.join(work, target)
        with open(path, encoding="utf-8") as f:
            orig = f.read()
        gen = py_mutants(orig) if args.lang == "python" else cpp_mutants(orig)
        try:
            for line, desc, mutated in gen:
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(mutated)
                try:
                    ok = run(work, args.timeout)
                except subprocess.TimeoutExpired:
                    ok = False  # endless loop counts as detected
                if ok is None:
                    invalid += 1
                elif ok:
                    survived += 1
                    survivors.append(f"{target}:{line}  {desc}")
                    print(f"SURVIVED {target}:{line}  {desc}", flush=True)
                else:
                    killed += 1
        finally:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(orig)
    total = killed + survived
    score = 100.0 * killed / total if total else 0
    print(
        f"\n{total} mutants, {killed} killed, {survived} survived, {invalid} did not compile, "
        f"score {score:.0f} % ({time.time() - t0:.0f} s)"
    )
    shutil.rmtree(os.path.dirname(work), ignore_errors=True)


if __name__ == "__main__":
    main()
