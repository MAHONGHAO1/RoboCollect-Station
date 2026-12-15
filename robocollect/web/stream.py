"""On-demand WebSocket telemetry + JPEG preview multiplexer (zero work when paused)."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from ..engine.session import EdgeSessionController


async def handle_telemetry_websocket(
    websocket: WebSocket,
    controller: EdgeSessionController,
    *,
    interval_s: float = 0.08,
) -> None:
    """Stream live telemetry and optional downsampled JPEG previews while tab is visible."""
    await websocket.accept()
    state_flags = {"paused": False, "include_video": True}

    async def _recv_commands() -> None:
        try:
            while True:
                raw = await websocket.receive_text()
                _apply_client_msg(raw, state_flags, controller)
        except WebSocketDisconnect:
            return

    recv_task = asyncio.create_task(_recv_commands())
    try:
        while not recv_task.done():
            if state_flags["paused"]:
                await asyncio.sleep(0.25)
                continue
            payload = await _build_ws_payload(controller, state_flags["include_video"])
            await websocket.send_json(payload)
            await asyncio.sleep(interval_s)
    except WebSocketDisconnect:
        pass
    finally:
        recv_task.cancel()


def _apply_client_msg(
    raw: str, flags: dict[str, bool], controller: EdgeSessionController
) -> None:
    try:
        msg = json.loads(raw)
    except ValueError:
        return
    if not isinstance(msg, dict):
        return
    if "paused" in msg:
        flags["paused"] = bool(msg["paused"])
    if "include_video" in msg:
        flags["include_video"] = bool(msg["include_video"])
    if "control" in msg and isinstance(msg["control"], dict):
        controller.send_control_input(msg["control"])


async def _build_ws_payload(
    controller: EdgeSessionController, include_video: bool
) -> dict[str, Any]:
    snap = controller.snapshot()
    payload: dict[str, Any] = {
        "type": "telemetry",
        "state": snap["state"],
        "telemetry": snap["telemetry"],
        "camera_status": snap["camera_status"],
        "joint_preview": snap["joint_preview"],
        "scene_3d": snap["scene_3d"],
        "episodes_count": len(snap["episodes"]),
        "quarantined_count": len(snap["quarantined_runs"]),
        "chaos": snap["chaos"],
    }
    if include_video:
        jpegs = await asyncio.to_thread(controller.latest_preview_jpegs)
        snap = controller.snapshot()
        payload = {
            "type": "telemetry",
            "state": snap["state"],
            "telemetry": snap["telemetry"],
            "camera_status": snap["camera_status"],
            "joint_preview": snap["joint_preview"],
            "scene_3d": snap["scene_3d"],
            "episodes_count": len(snap["episodes"]),
            "quarantined_count": len(snap["quarantined_runs"]),
            "chaos": snap["chaos"],
            "frames": {
                cam_key: base64.b64encode(raw_bytes).decode("ascii")
                for cam_key, raw_bytes in jpegs.items()
            },
        }
        return payload
    return payload
