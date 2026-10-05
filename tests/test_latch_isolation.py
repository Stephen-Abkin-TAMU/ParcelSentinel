"""Design rule 1: the latch driver is importable only by the access-control package."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACCESS_DIR = ROOT / "edge" / "access"


def python_files():
    for base in (ROOT / "edge", ROOT / "tests", ROOT / "scripts"):
        if base.exists():
            yield from base.rglob("*.py")


def test_no_module_outside_access_imports_latch():
    offenders = []
    for path in python_files():
        if ACCESS_DIR in path.parents:
            continue
        source = path.read_text()
        tree = ast.parse(source)
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                names = [mod] + [f"{mod}.{a.name}" for a in node.names]
            if any(n.endswith("_latch") or "._latch" in n or "GpioLatch" in n for n in names):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
        # Catch importlib / __import__ tricks too ("_latch" spelled as a string).
        if path.name != "test_latch_isolation.py" and ("_latch\"" in source or "_latch'" in source):
            offenders.append(f"{path.relative_to(ROOT)}: string reference to _latch")
    assert offenders == [], f"latch driver referenced outside edge/access: {offenders}"


def test_access_package_does_not_reexport_latch():
    import edge.access as access

    assert "GpioLatch" not in access.__all__
