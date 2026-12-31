"""FastAPI routes for Companion Watch Mode and Managed-Mode capture QC / review gate."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..engine.session import EdgeSessionController
from ..engine.state_machine import InvalidStateError
from ..version import APP_VERSION
from ..watch import CompanionWatchController


class DeskCornersRequest(BaseModel):
    front_left: list[float]
    front_right: list[float]
    back_left: list[float]
    back_right: list[float]


class ApproveReviewRequest(BaseModel):
    reason: str = "operator_manual_override"


class ResetCoverageRequest(BaseModel):
    task: str | None = None


def build_qc_review_router(controller: EdgeSessionController) -> APIRouter:
    """Routes for managed-mode red-light review gate, QC ledger, and desk calibration."""
    router = APIRouter()

    @router.post("/api/recording/review/discard")
    def post_review_discard() -> dict[str, Any]:
        try:
            return controller.discard_pending_review()
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/api/recording/review/approve")
    def post_review_approve(req: ApproveReviewRequest | None = None) -> dict[str, Any]:
        try:
            return controller.approve_pending_review(
                reason=req.reason if req else "operator_manual_override"
            )
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/api/qc/ledger")
    def get_qc_ledger() -> dict[str, Any]:
        snap = controller.snapshot()
        return {
            "latest_qc_report": snap.get("latest_qc_report"),
            "pending_review": snap.get("pending_review"),
            "coverage": snap.get("coverage"),
            "qc_ledger": snap.get("qc_ledger", []),
        }

    @router.post("/api/qc/calibrate-corners")
    def post_qc_calibrate(req: DeskCornersRequest) -> dict[str, Any]:
        bounds = controller.review_gate.set_desk_bounds(req.model_dump())
        return {"ok": True, "desk_bounds": bounds}

    @router.post("/api/qc/reset-coverage")
    def post_qc_reset(req: ResetCoverageRequest | None = None) -> dict[str, Any]:
        controller.review_gate.reset_coverage(task=req.task if req else None)
        return {"ok": True}

    return router


def build_watch_router(
    watcher: CompanionWatchController, *, frontend_version_match: bool = True
) -> APIRouter:
    """Routes for zero-intrusion read-only Companion Watch Mode (`robocollect watch`)."""
    router = APIRouter()

    @router.get("/api/health")
    def get_watch_health() -> dict[str, Any]:
        snap = watcher.snapshot()
        return {
            "status": "ok",
            "version": APP_VERSION,
            "ui_mode": "watch",
            "state": snap["watcher_status"],
            "scope": "loopback",
            "frontend_version_match": frontend_version_match,
        }

    @router.get("/api/watch/state")
    def get_watch_state() -> dict[str, Any]:
        return watcher.snapshot()

    @router.post("/api/watch/poll")
    def post_watch_poll() -> dict[str, Any]:
        reports = watcher.poll_once()
        return {"ok": True, "evaluated": len(reports), "state": watcher.snapshot()}

    @router.post("/api/watch/calibrate-corners")
    def post_watch_calibrate(req: DeskCornersRequest) -> dict[str, Any]:
        bounds = watcher.set_desk_bounds(req.model_dump())
        return {"ok": True, "desk_bounds": bounds}

    @router.post("/api/watch/reset-coverage")
    def post_watch_reset(req: ResetCoverageRequest | None = None) -> dict[str, Any]:
        watcher.reset_coverage(task=req.task if req else None)
        return {"ok": True}

    @router.websocket("/ws/watch")
    async def ws_watch(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            while True:
                await websocket.send_json({"type": "watch_state", **watcher.snapshot()})
                await asyncio.sleep(0.5)
        except (WebSocketDisconnect, RuntimeError):
            return

    return router
