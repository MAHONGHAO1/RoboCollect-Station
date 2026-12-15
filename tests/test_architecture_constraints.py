"""Automated architecture guardrails enforcing CONSTRAINTS.md anti-rot rules."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import tomllib

from robocollect.version import APP_VERSION

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_LINES = 300

_PERSONAL_PATH_RE = re.compile(r"([A-Za-z]:\\\\Users\\\\|[A-Za-z]:/Users/|/Users/\w+/|/home/\w+/)")
_SUPPRESSION_RE = re.compile(r"(#\s*noqa\b|#\s*type:\s*ignore\b|@ts-ignore\b|eslint-disable\b)")


def _iter_prod_python() -> list[Path]:
    return sorted((REPO_ROOT / "robocollect").rglob("*.py"))


def _iter_prod_frontend() -> list[Path]:
    src = REPO_ROOT / "frontend" / "src"
    files = list(src.rglob("*.ts")) + list(src.rglob("*.tsx"))
    return sorted(p for p in files if not p.name.endswith(".test.ts") and not p.name.endswith(".test.tsx"))


def test_file_line_limits_enforced() -> None:
    oversized: list[str] = []
    for path in [*_iter_prod_python(), *_iter_prod_frontend()]:
        lines = len(path.read_text(encoding="utf-8").splitlines())
        if lines > MAX_LINES:
            oversized.append(f"{path.relative_to(REPO_ROOT)}: {lines} lines > {MAX_LINES}")
    assert not oversized, "Files exceeding 300-line ceiling:\n" + "\n".join(oversized)


def _extract_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
    return mods


def test_plugin_layer_dependency_direction() -> None:
    plugin_dirs = ("adapters", "sinks", "faults", "preflight")
    violations: list[str] = []
    for layer in plugin_dirs:
        for path in sorted((REPO_ROOT / "robocollect" / layer).rglob("*.py")):
            imports = _extract_imports(path)
            for mod in imports:
                if mod in ("robocollect.web", "web", "robocollect.cli", "cli") or mod.startswith(
                    ("robocollect.web.", "web.", "robocollect.cli.", "cli.")
                ):
                    violations.append(f"{path.relative_to(REPO_ROOT)} imports forbidden {mod!r}")
    for ipc_file in ("writer_ipc.py", "writer_process.py"):
        path = REPO_ROOT / "robocollect" / "engine" / ipc_file
        for mod in _extract_imports(path):
            if "lerobot_v21" in mod:
                violations.append(f"{path.relative_to(REPO_ROOT)} couples directly to {mod!r}")
    assert not violations, "Architecture dependency violations:\n" + "\n".join(violations)


def test_zero_hardcoded_personal_paths() -> None:
    hits: list[str] = []
    scan_paths = [
        *_iter_prod_python(),
        *sorted((REPO_ROOT / "tests").rglob("*.py")),
        *_iter_prod_frontend(),
    ]
    for path in scan_paths:
        if path.name == "test_architecture_constraints.py":
            continue
        text = path.read_text(encoding="utf-8")
        if _PERSONAL_PATH_RE.search(text):
            hits.append(str(path.relative_to(REPO_ROOT)))
    assert not hits, f"Hardcoded personal paths found in: {hits}"


def test_zero_unapproved_lint_or_type_suppressions() -> None:
    hits: list[str] = []
    for path in [*_iter_prod_python(), *_iter_prod_frontend()]:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if _SUPPRESSION_RE.search(line):
                hits.append(f"{path.relative_to(REPO_ROOT)}:{lineno}: {line.strip()}")
    assert not hits, "Unapproved suppressions found:\n" + "\n".join(hits)


def test_version_alignment_across_backend_frontend_and_release_stamp() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == APP_VERSION

    pkg_json = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert pkg_json["version"] == APP_VERSION

    stamp_path = REPO_ROOT / "robocollect" / "_frontend_dist" / "release.json"
    if stamp_path.is_file():
        stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
        assert stamp["app_version"] == APP_VERSION
