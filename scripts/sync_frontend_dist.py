"""Sync built frontend/dist into robocollect/_frontend_dist for wheel packaging."""

from __future__ import annotations

from pathlib import Path
import shutil


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    src = root / "frontend" / "dist"
    dst = root / "robocollect" / "_frontend_dist"
    if not (src / "index.html").is_file():
        raise FileNotFoundError(f"Missing built frontend at {src}; run `cd frontend && npm run build` first.")
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    (dst / ".gitkeep").write_text("", encoding="utf-8")
    print(f"Synced {src} -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
