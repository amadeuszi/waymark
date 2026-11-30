"""Every module of the harness uses what it imports (a standard-library check: CI has no linter)."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]


def unused_imports(path: Path) -> list[str]:
    """`file:line name` for each top-level import that the module never names."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    exported = set()
    for node in tree.body:  # names listed in __all__ count as used
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "__all__" for t in node.targets):
            exported = {elt.value for elt in getattr(node.value, "elts", []) if isinstance(elt, ast.Constant)}
    found = []
    for node in tree.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)) or getattr(node, "module", None) == "__future__":
            continue
        for alias in node.names:
            name = (alias.asname or alias.name).split(".")[0]
            if name not in used and name not in exported:
                found.append(f"{path.relative_to(HARNESS)}:{node.lineno} {name}")
    return found


class Imports(unittest.TestCase):
    def test_no_unused_imports(self):
        found = [line for path in sorted(HARNESS.rglob("*.py")) for line in unused_imports(path)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
