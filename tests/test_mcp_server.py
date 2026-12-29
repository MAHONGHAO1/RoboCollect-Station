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

from robocollect.mcp_server.backend import (
    SessionBackend,
    apply_session_and_sim_control,
    record_timed_episode,
    validate_output_dir,
)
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


class _FakeHardwareBackend(SessionBackend):
    """Minimal stub testing MCP guardrails without physical hardware."""

    def __init__(self, *, adapter_mode: str = "hardware_robot", crash_on_poll: bool = False) -> None:
        self._adapter_mode = adapter_mode
        self._crash_on_poll = crash_on_poll
        self._state = "ARMED"
        self._polls = 0
        self.control_calls = 0
        self.stop_calls = 0

    @property
    def mode_label(self) -> str:
        return "fake_hw"

    def snapshot(self) -> dict[str, Any]:
        if self._crash_on_poll and self._state == "RECORDING":
            self._polls += 1
            if self._polls >= 2:
                self._state = "QUARANTINED"
        return {
            "app_version": "0.4.1",
            "state": self._state,
            "output_dir": "/tmp/fake",
            "adapter": {"adapter_id": "lerobot_so101", "mode": self._adapter_mode},
            "incidents": [{"event": "writer_killed"}] if self._state == "QUARANTINED" else [],
        }

    def capabilities(self, robodata_cli: str | None) -> dict[str, Any]:
        _ = robodata_cli
        return {}

    def configure(self, **kwargs: Any) -> dict[str, Any]:
        _ = kwargs
        return self.snapshot()

    def send_control(
        self, dx: float = 0.0, dy: float = 0.0, extra: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        _ = (dx, dy, extra)
        self.control_calls += 1
        return {"ok": True}

    def run_preflight(self) -> dict[str, Any]:
        self._state = "ARMED"
        return {"preflight": {"passed": True}, "state": "ARMED"}

    def start_recording(self, task_prompt: str | None = None) -> dict[str, Any]:
        _ = task_prompt
        self._state = "RECORDING"
        return {"state": "RECORDING"}

    def stop_recording(self) -> dict[str, Any]:
        self.stop_calls += 1
        self._state = "IDLE"
        return {"ok": True}

    def update_chaos(self, patch: dict[str, Any]) -> dict[str, Any]:
        return patch

    def kill_writer_now(self) -> dict[str, Any]:
        self._state = "QUARANTINED"
        return {"killed": True}

    def recover_quarantine(self) -> dict[str, Any]:
        self._state = "IDLE"
        return {"recovered_count": 1}

    def discard_last(self) -> dict[str, Any]:
        return {"discarded": True}

    def shutdown(self) -> None:
        return None


def test_mcp_blocks_teleop_on_hardware_adapters() -> None:
    for mode in ("hardware_robot", "hardware_camera", ""):
        stub = _FakeHardwareBackend(adapter_mode=mode)
        _snap, blocked = apply_session_and_sim_control(
            stub,
            cfg_kwargs={},
            control_dx=0.2,
            control_dy=-0.1,
            extra={"gripper": 0.5},
        )
        assert blocked is not None
        assert "simulation" in blocked
        assert stub.control_calls == 0


def test_mcp_timed_recording_aborts_early_on_quarantine() -> None:
    stub = _FakeHardwareBackend(crash_on_poll=True)
    t0 = time.monotonic()
    res = record_timed_episode(stub, duration_s=10.0, auto_preflight=False)
    elapsed = time.monotonic() - t0
    assert res["ok"] is False
    assert res["aborted"] is True
    assert res["state"] == "QUARANTINED"
    assert stub.stop_calls == 0
    assert elapsed < 2.0


def test_mcp_run_verification_rejects_traversal_and_unc_paths(tmp_path: Path) -> None:
    for bad in ("../escape", r"\\server\share\out", "//server/share/out", "   "):
        with pytest.raises(ValueError):
            validate_output_dir(bad)

    mcp, backend = create_mcp_server(output_dir=tmp_path / "verify_guard")
    try:
        async def _check() -> None:
            raw = await mcp.call_tool(
                "run_verification", {"suite": "chaos", "output_dir": "../escape"}
            )
            content = raw[0] if isinstance(raw, tuple) else raw
            text = getattr(content[0], "text", "") if content else ""
            assert "Parent traversal" in text or "not allowed" in text

        try:
            asyncio.run(_check())
        except Exception as exc:
            assert "Parent traversal" in str(exc) or "not allowed" in str(exc)
    finally:
        backend.shutdown()
