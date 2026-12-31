"""REST API endpoints enforcing read-only GET semantics and non-bypassable preflight gates."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket
from pydantic import BaseModel, Field

from ..cli import resolve_robodata_cli
from ..engine.session import EdgeSessionController
from ..engine.state_machine import InvalidStateError
from ..version import APP_VERSION
from .stream import handle_telemetry_websocket


class ConfigUpdateRequest(BaseModel):
    adapter_id: str | None = None
    sink_id: str | None = None
    env_id: str | None = None
    fps: int | None = Field(default=None, ge=5, le=60)
    task_prompt: str | None = None
    output_dir: str | None = None
    strict_calib_sync: bool | None = None


class StartRecordingRequest(BaseModel):
    task_prompt: str | None = None


class ChaosPatchRequest(BaseModel):
    c1_camera_drop_s: float | None = Field(default=None, ge=0.0, le=10.0)
    c2_slow_disk_ms: float | None = Field(default=None, ge=0.0, le=500.0)
    c3_kill_writer_after_frames: int | None = Field(default=None, ge=0, le=1000)
    c4_preflight_disk_low: bool | None = None
    c4_preflight_encoder_fail: bool | None = None
    c5_timestamp_spike: bool | None = None


class ControlInputRequest(BaseModel):
    dx: float | None = Field(default=None, ge=-1.0, le=1.0)
    dy: float | None = Field(default=None, ge=-1.0, le=1.0)
    dz: float | None = Field(default=None, ge=-1.0, le=1.0)
    target_x: float | None = None
    target_y: float | None = None
    target_z: float | None = None
    gripper: float | None = Field(default=None, ge=0.0, le=1.0)
    mode: str | None = None
    arm: str | None = None
    reset: bool | None = None


def _safe_output_path(raw: str) -> Path:
    cleaned = raw.strip()
    unsafe_prefix = cleaned.startswith("\\\\") or cleaned.startswith("//")
    if not cleaned or unsafe_prefix or ".." in Path(cleaned).parts:
        raise HTTPException(status_code=400, detail="Invalid or unsafe output_dir path")
    return Path(cleaned).expanduser().resolve()


def _parse_robodata_report(out_dir: Path) -> list[dict[str, Any]]:
    report_file = out_dir / "quality_report.json"
    if not report_file.is_file():
        return []
    try:
        summary = json.loads(report_file.read_text(encoding="utf-8"))
        eps = summary.get("episodes", []) if isinstance(summary, dict) else []
        return eps if isinstance(eps, list) else []
    except ValueError:
        return []


def _run_robodata_handoff_check(dataset_root: Path) -> dict[str, Any]:
    exe = resolve_robodata_cli()
    open_cmd = f'robodata open "{dataset_root}"'
    check_cmd = f'robodata check --data-root "{dataset_root}" --fail-on-incomplete'
    if not exe:
        return {
            "robodata_installed": False,
            "checked": False,
            "open_command": open_cmd,
            "check_command": check_cmd,
            "install_hint": "pip install robodata-workbench",
        }
    with tempfile.TemporaryDirectory(prefix="robocollect_rdcheck_") as tmp_dir:
        out_dir = Path(tmp_dir) / "report"
        proc = subprocess.run(
            [exe, "check", "--data-root", str(dataset_root), "--output", str(out_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        episodes = _parse_robodata_report(out_dir)
        issues = [issue for ep in episodes for issue in ep.get("issues", [])]
        return {
            "robodata_installed": True,
            "checked": True,
            "passed": proc.returncode == 0,
            "returncode": proc.returncode,
            "episodes_checked": len(episodes),
            "issues_count": len(issues),
            "issues_preview": issues[:12],
            "open_command": open_cmd,
            "check_command": check_cmd,
        }


def _register_read_routes(
    router: APIRouter,
    controller: EdgeSessionController,
    frontend_version_match: bool,
    ui_mode: str,
) -> None:
    @router.get("/api/health")
    def get_health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": APP_VERSION,
            "ui_mode": ui_mode,
            "state": controller.state.value,
            "scope": "loopback",
            "frontend_version_match": frontend_version_match,
        }

    @router.get("/api/state")
    def get_state() -> dict[str, Any]:
        return controller.snapshot()

    @router.get("/api/adapters")
    def get_adapters() -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = controller.snapshot()["available_adapters"]
        return result

    @router.get("/api/sinks")
    def get_sinks() -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = controller.snapshot()["available_sinks"]
        return result


def _register_config_routes(router: APIRouter, controller: EdgeSessionController) -> None:
    @router.post("/api/config")
    def post_config(req: ConfigUpdateRequest) -> dict[str, Any]:
        out_path = _safe_output_path(req.output_dir) if req.output_dir is not None else None
        try:
            return controller.configure(
                adapter_id=req.adapter_id,
                sink_id=req.sink_id,
                env_id=req.env_id,
                fps=req.fps,
                task_prompt=req.task_prompt,
                output_dir=out_path,
                strict_calib_sync=req.strict_calib_sync,
            )
        except (InvalidStateError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/api/preflight")
    def post_preflight() -> dict[str, Any]:
        try:
            report = controller.run_preflight()
            return {"preflight": report.to_dict(), "state": controller.state.value}
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


def _register_recording_routes(router: APIRouter, controller: EdgeSessionController) -> None:
    @router.post("/api/recording/start")
    def post_start(req: StartRecordingRequest | None = None) -> dict[str, Any]:
        try:
            return controller.start_recording(task_prompt=req.task_prompt if req else None)
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/api/recording/stop")
    def post_stop() -> dict[str, Any]:
        try:
            return controller.stop_recording()
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/api/recording/discard-last")
    def post_discard_last() -> dict[str, Any]:
        try:
            return controller.discard_last()
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


def _register_ops_routes(router: APIRouter, controller: EdgeSessionController) -> None:
    @router.post("/api/recovery")
    def post_recovery() -> dict[str, Any]:
        return controller.recover_quarantine()

    @router.post("/api/chaos")
    def post_chaos(req: ChaosPatchRequest) -> dict[str, Any]:
        patch = {k: v for k, v in req.model_dump().items() if v is not None}
        return {"chaos": controller.update_chaos(patch), "state": controller.state.value}

    @router.post("/api/chaos/kill-writer")
    def post_kill_writer() -> dict[str, Any]:
        try:
            return controller.trigger_writer_kill_now()
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/api/control")
    def post_control(req: ControlInputRequest) -> dict[str, Any]:
        payload = {k: v for k, v in req.model_dump().items() if v is not None}
        controller.send_control_input(payload)
        return {"ok": True}

    @router.post("/api/handoff/robodata")
    def post_handoff_robodata() -> dict[str, Any]:
        return _run_robodata_handoff_check(controller.output_dir)

    @router.websocket("/ws/telemetry")
    async def ws_telemetry(websocket: WebSocket) -> None:
        await handle_telemetry_websocket(websocket, controller)


def build_router(
    controller: EdgeSessionController,
    *,
    frontend_version_match: bool = True,
    ui_mode: str = "station",
) -> APIRouter:
    """Create FastAPI router bound to a single EdgeSessionController instance."""
    router = APIRouter()
    _register_read_routes(router, controller, frontend_version_match, ui_mode)
    _register_config_routes(router, controller)
    _register_recording_routes(router, controller)
    _register_ops_routes(router, controller)
    return router
