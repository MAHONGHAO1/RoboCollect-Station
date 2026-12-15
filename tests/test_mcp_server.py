"""End-to-end tests for RoboCollect MCP server (in-process, --attach HTTP proxy, and stdio client)."""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from robocollect.mcp_server.http_proxy import RemoteHttpBackend, _validate_attach_url
from robocollect.mcp_server.server import create_mcp_server
from robocollect.web.app import create_app


async def _call_tool_json(mcp: Any, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = await mcp.call_tool(name, args or {})
    content = raw[0] if isinstance(raw, tuple) else raw
    text = getattr(content[0], "text", "") if content else ""
    parsed: dict[str, Any] = json.loads(text)
    return parsed


def test_mcp_in_process_all_tools_and_confirm_guards(tmp_path: Path) -> None:
    ds_dir = tmp_path / "mcp_inproc"
    mcp, backend = create_mcp_server(output_dir=ds_dir, fps=30, width=160, height=120)
    try:
        async def _exercise() -> None:
            tools = await mcp.list_tools()
            names = {t.name for t in tools}
            assert names == {
                "get_session_status",
                "list_capabilities",
                "configure_session",
                "run_preflight",
                "record_episode",
                "chaos_control",
                "recover_or_discard",
                "run_verification",
            }
            by_name = {t.name: t for t in tools}
            assert by_name["get_session_status"].annotations.readOnlyHint is True
            assert by_name["chaos_control"].annotations.destructiveHint is True
            assert by_name["recover_or_discard"].annotations.destructiveHint is True

            prompts = await mcp.list_prompts()
            assert {p.name for p in prompts} == {
                "collect_and_verify_workflow",
                "chaos_resilience_drill",
            }

            caps = await _call_tool_json(mcp, "list_capabilities")
            assert caps["extras"]["mcp"] is True
            assert any(a["adapter_id"] == "synthetic" for a in caps["adapters"])

            cfg = await _call_tool_json(
                mcp,
                "configure_session",
                {"task_prompt": "mcp_task_01", "control_dx": 0.4, "control_dy": -0.2},
            )
            assert cfg["task_prompt"] == "mcp_task_01"

            pf = await _call_tool_json(mcp, "run_preflight")
            assert pf["state"] == "ARMED"
            assert pf["preflight"]["passed"] is True

            rec = await _call_tool_json(
                mcp, "record_episode", {"mode": "timed", "duration_s": 0.6}
            )
            assert rec["ok"] is True
            assert rec["result"]["frames_written"] >= 8

            # Start recording -> confirm=False must block kill_writer -> confirm=True kills it
            st = await _call_tool_json(mcp, "record_episode", {"mode": "start"})
            assert st["state"] == "RECORDING"
            time.sleep(0.25)

            blocked_kill = await _call_tool_json(
                mcp, "chaos_control", {"action": "kill_writer", "confirm": False}
            )
            assert blocked_kill["blocked"] is True

            killed = await _call_tool_json(
                mcp, "chaos_control", {"action": "kill_writer", "confirm": True}
            )
            assert killed["killed"] is True

            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                cur = await _call_tool_json(mcp, "get_session_status")
                if cur["state"] == "QUARANTINED":
                    break
                time.sleep(0.05)
            assert (await _call_tool_json(mcp, "get_session_status"))["state"] == "QUARANTINED"

            recov = await _call_tool_json(mcp, "recover_or_discard", {"action": "recover"})
            assert recov["recovered_count"] >= 1

            blocked_disc = await _call_tool_json(
                mcp, "recover_or_discard", {"action": "discard_last", "confirm": False}
            )
            assert blocked_disc["blocked"] is True

            disc = await _call_tool_json(
                mcp, "recover_or_discard", {"action": "discard_last", "confirm": True}
            )
            assert disc["discarded"] is True

            bench = await _call_tool_json(
                mcp,
                "run_verification",
                {
                    "suite": "bench",
                    "duration_s": 1.2,
                    "width": 160,
                    "height": 120,
                    "output_dir": str(tmp_path / "mcp_bench"),
                },
            )
            assert bench["passed"] is True

        asyncio.run(_exercise())
    finally:
        backend.shutdown()


def test_mcp_attach_http_proxy_drives_live_server(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _validate_attach_url("http://192.168.1.50:8764")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    app = create_app(output_dir=tmp_path / "live_attach", fps=30, width=160, height=120)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 8.0
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        assert server.started

        proxy = RemoteHttpBackend(f"http://127.0.0.1:{port}")
        assert proxy.mode_label.startswith("attached:")
        assert proxy.snapshot()["state"] == "IDLE"
        assert proxy.capabilities(None)["adapters"]
        assert proxy.configure(task_prompt="attached_task")["task_prompt"] == "attached_task"
        assert proxy.send_control(0.3, -0.3)["ok"] is True
        assert proxy.run_preflight()["state"] == "ARMED"
        assert proxy.start_recording()["state"] == "RECORDING"
        time.sleep(0.5)
        assert proxy.stop_recording()["ok"] is True
        assert proxy.discard_last()["discarded"] is True
        proxy.shutdown()
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def test_mcp_real_stdio_client_handshake_and_record(tmp_path: Path) -> None:
    ds_dir = tmp_path / "stdio_session"
    repo_root = Path(__file__).resolve().parents[1]

    async def _run_stdio() -> None:
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "robocollect.cli",
                "mcp",
                "--output-dir",
                str(ds_dir),
                "--width",
                "160",
                "--height",
                "120",
            ],
            cwd=str(repo_root),
        )
        async with (
            stdio_client(params) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            tools_resp = await session.list_tools()
            assert len(tools_resp.tools) == 8

            res = await session.call_tool(
                "record_episode",
                {"mode": "timed", "duration_s": 0.6, "task_prompt": "stdio_e2e_task"},
            )
            payload = json.loads(res.content[0].text)
            assert payload["ok"] is True
            assert (ds_dir / "meta" / "info.json").is_file()
            assert (ds_dir / "data" / "chunk-000" / "episode_000000.parquet").is_file()

    asyncio.run(_run_stdio())
