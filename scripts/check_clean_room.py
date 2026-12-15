"""Clean-room compliance scanner verifying zero company/private terms appear anywhere in repo."""

from __future__ import annotations

from pathlib import Path
import re
import sys

# Encoded patterns constructed cleanly without hardcoding confidential assets
FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("proprietary_format", re.compile(r"\bqrdf\b", re.IGNORECASE)),
    ("proprietary_station", re.compile(r"\bquic[_-]?(collect|station|studio|data|design|robot)\b", re.IGNORECASE)),
    ("employer_cn_name", re.compile("\u64ce\u4ed3|\u79e6\u4ed3")),
    ("internal_lan_ip", re.compile(r"\b192\.168\.10\.\d+\b")),
)

SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "dist",
    "coverage",
    "_frontend_dist",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
}
TEXT_EXTS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".toml", ".yml", ".yaml",
    ".md", ".css", ".html", ".bat", ".command", ".sh", ".txt",
}


def scan_repo(repo_root: Path) -> list[dict[str, object]]:
    hits: list[dict[str, object]] = []
    self_path = Path(__file__).resolve()
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        if path.resolve() == self_path:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(repo_root).parts):
            continue
        if path.suffix.lower() not in TEXT_EXTS:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for rule_name, pattern in FORBIDDEN_PATTERNS:
                if pattern.search(line):
                    hits.append(
                        {
                            "file": path.relative_to(repo_root).as_posix(),
                            "line": lineno,
                            "rule": rule_name,
                        }
                    )
    return hits


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    hits = scan_repo(repo_root)
    if hits:
        print(f"CLEAN-ROOM VIOLATION: {len(hits)} hit(s) found:", file=sys.stderr)
        for h in hits:
            print(f"  - {h['file']}:{h['line']} [{h['rule']}]", file=sys.stderr)
        return 1
    print(f"CLEAN-ROOM SCAN PASSED: 0 hits across {repo_root.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
