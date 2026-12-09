"""The package's layers: each subpackage imports only the basics and the layers below it."""

import ast
import tempfile
import unittest
from pathlib import Path

from fakes import BIN

PACKAGE = BIN / "nightflow"

# Lowest first; subpackages on one layer don't import each other. cli sits above them all.
BASICS = {"core", "text", "kinds", "stops", "process", "settings"}
LAYERS = [{"folder", "git", "github"}, {"agent"}, {"report"}, {"flows"}, {"night"}]
ENTRY = "cli"


def level(module):
    """A module's layer, from its dotted path under nightflow: 0 for a basic, one up per layer
    of LAYERS, and the top for cli. None: a top-level module that is no basic."""
    top = module.split(".")[0]
    if module == ENTRY:
        return len(LAYERS) + 1
    if module in BASICS:
        return 0
    return next((i for i, layer in enumerate(LAYERS, 1) if top in layer), None)


def imports(path, package_dir):
    """(line, dotted module under the package) for each import of the package in the file at
    `path`: relative (from ..report import x) or by its name (import nightflow.report)."""
    package = list(path.relative_to(package_dir).parts[:-1])
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names = [a.name.split(".") for a in node.names]
            found += [(node.lineno, ".".join(n[1:])) for n in names if n[0] == "nightflow"]
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        parts = (node.module or "").split(".") if node.module else []
        if node.level:
            base = package[: len(package) - (node.level - 1)] + parts
        elif parts[:1] == ["nightflow"]:
            base = parts[1:]
        else:
            continue
        if node.module and base:
            found.append((node.lineno, ".".join(base)))
        else:  # from . import process, worktrees; from nightflow import core
            found += [(node.lineno, ".".join([*base, a.name])) for a in node.names]
    return found


def wrong_imports(package_dir=PACKAGE):
    """Each import that points up a layer or across one, as `file:line imports module, ...`."""
    wrong = []
    for path in sorted(package_dir.rglob("*.py")):
        rel = path.relative_to(package_dir)
        if rel.name == "__init__.py" and len(rel.parts) == 1:
            continue  # the package's own __init__ gathers every module for its users
        module = ".".join(rel.with_suffix("").parts)
        mine = level(module)
        if mine is None:
            wrong.append(
                f"{rel.as_posix()}: a top-level module that is no basic; put it in a layer"
            )
            continue
        for line, target in imports(path, package_dir):
            theirs = level(target)
            if theirs is None or not target:
                continue  # a top-level module that is no basic, reported once as its own file
            other = target.split(".")[0] != module.split(".")[0]
            if theirs > mine or (theirs == mine and mine > 0 and other):
                wrong.append(
                    f"{rel.as_posix()}:{line} imports nightflow.{target}, a layer not below it"
                )
    return wrong


class Layers(unittest.TestCase):
    def test_every_import_points_down_a_layer(self):
        self.assertEqual(wrong_imports(), [])

    def test_an_import_up_or_across_a_layer_is_named_with_its_file_and_line(self):
        files = {
            "core.py": "",
            "flow.py": "",  # a top-level module that is no basic
            "agent/run.py": "from .. import core\nfrom ..report.page import x\n",
            "report/page.py": "from ..agent import run\n",
            "git/reads.py": "from ..github.seam import y\n",
            "git/work.py": "from .. import report\nimport nightflow.night.loop\n",
            "github/seam.py": "from nightflow.agent.run import z\nfrom nightflow import core\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).parent.mkdir(exist_ok=True)
                Path(tmp, name).write_text(text)
            self.assertEqual(
                wrong_imports(Path(tmp)),
                [
                    "agent/run.py:2 imports nightflow.report.page, a layer not below it",
                    "flow.py: a top-level module that is no basic; put it in a layer",
                    "git/reads.py:1 imports nightflow.github.seam, a layer not below it",
                    "git/work.py:1 imports nightflow.report, a layer not below it",
                    "git/work.py:2 imports nightflow.night.loop, a layer not below it",
                    "github/seam.py:1 imports nightflow.agent.run, a layer not below it",
                ],
            )


if __name__ == "__main__":
    unittest.main()
