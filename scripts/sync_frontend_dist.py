"""Sync built frontend/dist into robocollect/_frontend_dist and stamp release.json."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


def _load_app_version(root: Path) -> str:
    root_str = str(root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    from robocollect.version import APP_VERSION

    return APP_VERSION


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    app_version = _load_app_version(root)
    src = root / "frontend" / "dist"
    dst = root / "robocollect" / "_frontend_dist"
    if not (src / "index.html").is_file():
        raise FileNotFoundError(
            f"Missing built frontend at {src}; run `cd frontend && npm run build` first."
        )
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    (dst / ".gitkeep").write_text("", encoding="utf-8")
    release_meta = {
        "app_version": app_version,
        "built_at_iso": datetime.now(timezone.utc).isoformat(),
    }
    (dst / "release.json").write_text(
        json.dumps(release_meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Synced {src} -> {dst} (app_version={app_version})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
