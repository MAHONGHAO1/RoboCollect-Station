"""FastAPI application factory with bundled frontend static serving and version lock."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from ..engine.session import EdgeSessionController
from ..version import APP_VERSION
from ..watch import CompanionWatchController
from .calibration_routes import build_calibration_router
from .routes import build_router
from .watch_routes import build_qc_review_router, build_watch_router


def _frontend_dist_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "_frontend_dist"


def _check_frontend_release_match(dist_dir: Path) -> bool:
    release_file = dist_dir / "release.json"
    if not release_file.is_file():
        return False
    try:
        meta = json.loads(release_file.read_text(encoding="utf-8"))
        return str(meta.get("app_version", "")) == APP_VERSION
    except (OSError, ValueError):
        return False


def create_app(
    *,
    output_dir: Path | None = None,
    adapter_id: str = "synthetic",
    fps: int = 30,
    width: int = 640,
    height: int = 480,
    adapter_options: dict[str, Any] | None = None,
    ui_mode: str = "station",
    watch_dir: Path | None = None,
    watch_state_dir: Path | None = None,
) -> FastAPI:
    """Build a loopback-only FastAPI app for station, demo, or read-only watch mode."""
    dist_dir = _frontend_dist_dir()
    version_match = _check_frontend_release_match(dist_dir)

    if ui_mode == "watch":
        target_watch = watch_dir or Path.cwd()
        watcher = CompanionWatchController(target_watch, state_dir=watch_state_dir)

        @asynccontextmanager
        async def watch_lifespan(_app: FastAPI) -> AsyncIterator[None]:
            watcher.start()
            try:
                yield
            finally:
                watcher.stop()

        app = FastAPI(title="RoboCollect Watch", version=APP_VERSION, lifespan=watch_lifespan)
        app.state.watcher = watcher
        app.include_router(build_watch_router(watcher, frontend_version_match=version_match))
    else:
        target_dir = output_dir or (Path.home() / ".cache" / "robocollect" / "session")
        controller = EdgeSessionController(
            output_dir=target_dir,
            adapter_id=adapter_id,
            fps=fps,
            width=width,
            height=height,
            adapter_options=adapter_options,
        )

        @asynccontextmanager
        async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
            try:
                yield
            finally:
                controller.shutdown()

        app = FastAPI(title="RoboCollect Station", version=APP_VERSION, lifespan=lifespan)
        app.state.controller = controller
        app.include_router(
            build_router(controller, frontend_version_match=version_match, ui_mode=ui_mode)
        )
        app.include_router(build_calibration_router(controller))
        app.include_router(build_qc_review_router(controller))

    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", response_model=None)
    def serve_index() -> FileResponse | HTMLResponse:
        index_html = dist_dir / "index.html"
        if index_html.is_file():
            return FileResponse(str(index_html))
        return HTMLResponse(
            "<!doctype html><html><body><h1>RoboCollect Station API</h1>"
            "<p>Frontend bundle not built. Run <code>cd frontend && npm run build</code>.</p>"
            "</body></html>",
            status_code=200,
        )

    return app
