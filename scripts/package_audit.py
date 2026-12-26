"""Report package cycles, keeping function-local imports and top-level files visible as separate views.

Run with python -m scripts.package_audit. This is a diagnostic, not a pass/fail threshold.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

from scripts.architecture_guard import SourceFile, _find_cycles, _load_sources, _resolve_import

PACKAGE = "fantasy_simulator"


class _Dependencies(ast.NodeVisitor):
    """Collect static imports in executable branches and keep one concrete source for each edge."""

    def __init__(self) -> None:
        self.source: SourceFile
        self.local = False
        self.edges: dict[tuple[str, str, bool], str] = {}

    def scan(self, source: SourceFile) -> None:
        self.source = source
        self.visit(source.tree)

    def visit_If(self, node: ast.If) -> None:
        test = ast.unparse(node.test)
        if test in ("TYPE_CHECKING", "typing.TYPE_CHECKING"):
            for item in node.orelse:
                self.visit(item)
        elif test in ("not TYPE_CHECKING", "not typing.TYPE_CHECKING"):
            for item in node.body:
                self.visit(item)
        else:
            self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        outer = self.local
        self.local = True
        self.generic_visit(node)
        self.local = outer

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for target in _resolve_import(self.source.module_name, node):
            self._record(target, node.lineno)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._record(alias.name, node.lineno)

    def _record(self, name: str, line: int) -> None:
        if not name.startswith(PACKAGE + "."):
            return
        origin = self.source.module_name.split(".")[1]
        target = name.split(".")[1]
        if origin != target:
            self.edges.setdefault((origin, target, self.local), f"{self.source.relative_path}:{line}")

    def report(self, nodes: set[str], *, local: bool) -> dict[str, Any]:
        graph: dict[str, set[str]] = {name: set() for name in nodes}
        for origin, target, delayed in self.edges:
            if (local or not delayed) and origin in nodes and target in nodes:
                graph[origin].add(target)
        groups = sorted(_find_cycles(graph), key=lambda group: (-len(group), group))
        # An import inside a function can be the reason a group merges. Show the exact edge to investigate.
        examples = []
        for group in groups:
            for origin in group:
                for target in sorted(graph[origin].intersection(group)):
                    delayed = (origin, target, False) not in self.edges
                    examples.append({
                        "from": origin, "to": target, "local_only": delayed,
                        "source": self.edges[origin, target, delayed],
                    })
        return {"nodes": len(nodes), "edges": sum(map(len, graph.values())), "groups": groups, "links": examples}


def package_report(root: Path) -> dict[str, Any]:
    """Compare packages alone and with files such as world.py. Count each directed edge once."""
    sources = _load_sources(root, [PACKAGE])
    if not sources:
        raise ValueError(f"No Python sources under {root / PACKAGE}")
    packages: set[str] = set()
    files: set[str] = set()
    scanner = _Dependencies()
    for source in sources:
        parts = source.module_name.split(".")
        if not parts[1].startswith("_"):
            (files if len(parts) == 2 else packages).add(parts[1])
            scanner.scan(source)
    return {
        "sources": len(sources),
        "packages": scanner.report(packages, local=False),
        "packages_including_local": scanner.report(packages, local=True),
        "with_modules": scanner.report(packages | files, local=False),
        "with_modules_including_local": scanner.report(packages | files, local=True),
    }


if __name__ == "__main__":
    print(json.dumps(package_report(Path(__file__).resolve().parents[1]), indent=2))
