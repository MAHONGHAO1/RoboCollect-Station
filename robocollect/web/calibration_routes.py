"""FastAPI calibration & time-sync inspection, printable ChArUco board, and self-check routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from ..calibration import (
    BoardSpec,
    detect_charuco_corners,
    generate_charuco_board_png,
    run_virtual_charuco_verification,
    save_station_calibration,
    validate_calibration,
)
from ..engine.session import EdgeSessionController


class SaveCalibrationRequest(BaseModel):
    station_key: str
    calibration: dict[str, Any]


def _detect_live_corners(controller: EdgeSessionController) -> dict[str, Any]:
    jpegs = controller.latest_preview_jpegs(max_width=640, quality=90)
    if not jpegs:
        raise HTTPException(status_code=409, detail="No live camera frame available")
    import io

    import numpy as np
    from PIL import Image

    results: dict[str, Any] = {}
    for cam_key, raw in jpegs.items():
        rgb = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.uint8)
        det = detect_charuco_corners(rgb, BoardSpec())
        results[cam_key] = {
            "detected": det.detected,
            "num_corners": det.num_corners,
            "num_markers": det.num_markers,
        }
    return {"cameras": results}


def build_calibration_router(controller: EdgeSessionController) -> APIRouter:
    """Create calibration & sync API router mounted alongside core session routes."""
    router = APIRouter()

    @router.get("/api/calibration")
    def get_calibration_status() -> dict[str, Any]:
        snap = controller.snapshot()
        cal = snap.get("calibration") or {}
        cams = tuple(c["key"] for c in (snap.get("adapter") or {}).get("cameras", []))
        return {
            "calibration": cal,
            "validation": validate_calibration(cal, expected_cameras=cams),
            "sync_status": snap.get("sync_status") or {},
            "strict_calib_sync": bool(snap.get("strict_calib_sync", False)),
            "board_spec": BoardSpec().to_dict(),
        }

    @router.get("/api/calibration/board.png")
    def get_charuco_board_png() -> Response:
        try:
            png = generate_charuco_board_png(BoardSpec())
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"OpenCV ChArUco generator unavailable ([camera] extra required): {exc}",
            ) from exc
        return Response(content=png, media_type="image/png")

    @router.post("/api/calibration/verify-sim")
    def post_verify_sim_charuco() -> dict[str, Any]:
        info = controller.adapter_info
        robot_id = info.active_env or info.robot_type
        try:
            return run_virtual_charuco_verification(robot_id=robot_id)
        except ModuleNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"OpenCV ([camera] extra) required for ChArUco verification: {exc}",
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.post("/api/calibration/detect-frame")
    def post_detect_live_charuco() -> dict[str, Any]:
        return _detect_live_corners(controller)

    @router.post("/api/calibration/save")
    def post_save_calibration(req: SaveCalibrationRequest) -> dict[str, Any]:
        check = validate_calibration(req.calibration)
        if not check["valid"]:
            raise HTTPException(
                status_code=422, detail="; ".join(check.get("issues") or ["invalid"])
            )
        saved = save_station_calibration(req.station_key, req.calibration)
        return {"saved": True, "path": str(saved), "validation": check}

    return router
