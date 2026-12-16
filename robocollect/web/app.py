"""FastAPI application factory with bundled frontend static serving and version lock."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from ..engine.session import EdgeSessionController
from ..version import APP_VERSION
from .calibration_routes import build_calibration_router
from .routes import build_router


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
) -> FastAPI:
    """Build a loopback-only FastAPI app owning one EdgeSessionController."""
    target_dir = output_dir or (Path.home() / ".cache" / "robocollect" / "session")
    controller = EdgeSessionController(
        output_dir=target_dir,
        adapter_id=adapter_id,
        fps=fps,
        width=width,
        height=height,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            controller.shutdown()

    dist_dir = _frontend_dist_dir()
    version_match = _check_frontend_release_match(dist_dir)

    app = FastAPI(title="RoboCollect Station", version=APP_VERSION, lifespan=lifespan)
    app.state.controller = controller
    app.include_router(build_router(controller, frontend_version_match=version_match))
    app.include_router(build_calibration_router(controller))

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
