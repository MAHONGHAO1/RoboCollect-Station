"""FastMCP server factory and stdio runner for RoboCollect Station."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from ..version import APP_VERSION
from .backend import LocalSessionBackend, SessionBackend
from .http_proxy import RemoteHttpBackend
from .tools import register_robocollect_tools


def _resolve_robodata_cli() -> str | None:
    override = os.environ.get("ROBOCOLLECT_ROBODATA_BIN", "").strip()
    if override and Path(override).is_file():
        return str(Path(override))
    return shutil.which("robodata")


def create_mcp_server(
    *,
    output_dir: Path | None = None,
    adapter_id: str = "synthetic",
    env_id: str | None = None,
    sink_id: str = "lerobot_v21",
    fps: int = 30,
    width: int = 320,
    height: int = 240,
    attach_url: str | None = None,
) -> tuple[FastMCP, SessionBackend]:
    """Build a configured FastMCP server backed by either local engine or live HTTP cockpit."""
    backend: SessionBackend
    if attach_url:
        backend = RemoteHttpBackend(attach_url)
    else:
        backend = LocalSessionBackend(
            output_dir=output_dir or Path("./robocollect_mcp_session"),
            adapter_id=adapter_id,
            env_id=env_id,
            sink_id=sink_id,
            fps=fps,
            width=width,
            height=height,
        )

    mcp = FastMCP(
        name="robocollect-station",
        instructions=(
            f"RoboCollect Station v{APP_VERSION} MCP control plane ({backend.mode_label}). "
            "Always run preflight before recording. Destructive actions (kill_writer, "
            "discard_last) require explicit confirm=True."
        ),
    )
    register_robocollect_tools(mcp, backend, _resolve_robodata_cli)
    return mcp, backend


def run_mcp_server(
    *,
    output_dir: Path | None = None,
    adapter_id: str = "synthetic",
    env_id: str | None = None,
    sink_id: str = "lerobot_v21",
    fps: int = 30,
    width: int = 320,
    height: int = 240,
    attach_url: str | None = None,
) -> int:
    """Launch RoboCollect Station MCP server over stdio and shut down cleanly on exit."""
    mcp, backend = create_mcp_server(
        output_dir=output_dir,
        adapter_id=adapter_id,
        env_id=env_id,
        sink_id=sink_id,
        fps=fps,
        width=width,
        height=height,
        attach_url=attach_url,
    )
    try:
        mcp.run(transport="stdio")
        return 0
    finally:
        backend.shutdown()
