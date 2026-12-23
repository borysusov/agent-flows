"""The package's layers, as CODING-STANDARDS.md lists them: a module imports only the ones on the
lines above its own, so nothing imports in a circle."""

import ast
import re
import tempfile
import unittest
from pathlib import Path

from fakes import BIN, PLUGIN

PACKAGE = BIN / "nf"


def layers():
    """The modules on each numbered line of the standards' Layout section, lowest first."""
    text = (PLUGIN / "CODING-STANDARDS.md").read_text()
    layout = text.split("## Layout")[1].split("\n## ")[0]
    lines = re.findall(r"^\d+\. (.+)$", layout, re.M)
    modules = {p.stem for p in PACKAGE.glob("*.py")}
    return [set(re.findall(r"`(\w+)`", line)) & modules for line in lines]


def imports(path):
    """(line, module of the package) for each import of one in the file at `path`: relative
    (from .report import x), or by its name (import nf.report)."""
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names = [a.name.split(".") for a in node.names]
            yield from ((node.lineno, n[1]) for n in names if n[0] == "nf" and n[1:])
        elif isinstance(node, ast.ImportFrom) and (node.level or re.match(r"nf\b", node.module)):
            module = (node.module or "").split(".")[0 if node.level else 1 :]
            names = module[:1] if any(module) else [a.name for a in node.names]
            yield from ((node.lineno, name) for name in names)


def wrong_imports(package, order):
    """Each import of the modules in `package` that `order` (a set per layer, lowest first)
    doesn't allow, and each module it doesn't name."""
    level = {name: i for i, names in enumerate(order) for name in names}
    wrong = []
    for path in sorted(p for p in package.glob("*.py") if p.stem != "__init__"):
        if path.stem not in level:
            wrong.append(f"{path.name}: on no line of the layout")
            continue
        for line, name in imports(path):
            if level.get(name, len(order)) >= level[path.stem]:
                wrong.append(f"{path.name}:{line} imports {name}, not on a line above its own")
    return wrong


class Layers(unittest.TestCase):
    def test_every_import_is_of_a_module_on_a_line_above(self):
        self.assertEqual(wrong_imports(PACKAGE, layers()), [])

    def test_an_import_across_or_down_and_a_module_no_line_names_are_told(self):
        files = {
            "repo.py": "import os\nfrom . import lock\n",
            "lock.py": "from email import errors\n",
            "agent.py": "from .repo import x\nimport nf.lock\nfrom nf import repo\n",
            "screen.py": "from . import repo\nfrom nf.agent import y\nimport nf.night\n",
            "new.py": "",
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            self.assertEqual(
                wrong_imports(Path(tmp), [{"repo", "lock"}, {"agent", "screen"}]),
                [
                    "new.py: on no line of the layout",
                    "repo.py:2 imports lock, not on a line above its own",
                    "screen.py:2 imports agent, not on a line above its own",
                    "screen.py:3 imports night, not on a line above its own",
                ],
            )


if __name__ == "__main__":
    unittest.main()
