"""On-demand WebSocket telemetry + JPEG preview multiplexer (zero work when disconnected/paused)."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from ..engine.capture_loop import EdgeSessionController


async def handle_telemetry_websocket(
    websocket: WebSocket,
    controller: EdgeSessionController,
    *,
    interval_s: float = 0.12,
) -> None:
    """Stream live telemetry and optional downsampled JPEG previews while tab is visible."""
    await websocket.accept()
    paused = False
    include_video = True

    async def _recv_commands() -> None:
        nonlocal paused, include_video
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    if "paused" in msg:
                        paused = bool(msg["paused"])
                    if "include_video" in msg:
                        include_video = bool(msg["include_video"])
                    if "control" in msg and isinstance(msg["control"], dict):
                        controller.send_control_input(msg["control"])
        except WebSocketDisconnect:
            return

    recv_task = asyncio.create_task(_recv_commands())
    try:
        while not recv_task.done():
            if paused:
                await asyncio.sleep(0.25)
                continue
            snap = controller.snapshot()
            payload: dict[str, Any] = {
                "type": "telemetry",
                "state": snap["state"],
                "telemetry": snap["telemetry"],
                "camera_status": snap["camera_status"],
                "joint_preview": snap["joint_preview"],
                "episodes_count": len(snap["episodes"]),
                "quarantined_count": len(snap["quarantined_runs"]),
                "chaos": snap["chaos"],
            }
            if include_video:
                jpegs = await asyncio.to_thread(controller.latest_preview_jpegs)
                payload["frames"] = {
                    cam_key: base64.b64encode(raw_bytes).decode("ascii")
                    for cam_key, raw_bytes in jpegs.items()
                }
            await websocket.send_json(payload)
            await asyncio.sleep(interval_s)
    except WebSocketDisconnect:
        pass
    finally:
        recv_task.cancel()
