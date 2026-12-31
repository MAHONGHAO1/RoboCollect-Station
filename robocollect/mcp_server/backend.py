"""Session backend protocol and in-process EdgeSessionController adapter for MCP."""

from __future__ import annotations

import importlib.util
import sys
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from ..adapters.registry import list_adapters, sim_extra_installed
from ..engine.paths import SessionPaths
from ..engine.session import EdgeSessionController
from ..sinks.registry import list_sinks
from ..version import APP_VERSION

SIM_TELEOP_MODES: frozenset[str] = frozenset({"physics_sim", "synthetic"})


def validate_output_dir(raw: str) -> Path:
    """Validate and normalize a local MCP output_dir, rejecting UNC and '..' traversal."""
    text = raw.strip()
    if not text or text.startswith("\\\\") or text.startswith("//"):
        raise ValueError("UNC or empty output_dir paths are rejected")
    if ".." in Path(text).parts:
        raise ValueError("Parent traversal '..' in output_dir is not allowed")
    return SessionPaths.from_raw(Path(text)).root


def guard_sim_teleop_target(snap: dict[str, Any]) -> str | None:
    """Return a block reason if MCP teleop is attempted on a non-simulation adapter."""
    adapter = snap.get("adapter") or {}
    mode = str(adapter.get("mode") or "")
    if mode in SIM_TELEOP_MODES:
        return None
    adapter_id = str(adapter.get("adapter_id") or "unknown")
    allowed = ", ".join(sorted(SIM_TELEOP_MODES))
    return (
        f"MCP teleop control is restricted to simulation adapters ({allowed}); "
        f"refused for adapter '{adapter_id}' (mode='{mode or 'unknown'}'). "
        "Use hardware controls or WebGamepad for real devices."
    )


class SessionBackend(ABC):
    """Unified control surface implemented by both in-process and HTTP-attached backends."""

    @property
    @abstractmethod
    def mode_label(self) -> str:
        """Describe whether this backend runs in-process or attached to a live server."""

    @abstractmethod
    def snapshot(self) -> dict[str, Any]:
        """Return full session snapshot."""

    @abstractmethod
    def capabilities(self, robodata_cli: str | None) -> dict[str, Any]:
        """Return installed extras, adapters, and sinks."""

    @abstractmethod
    def configure(
        self,
        *,
        adapter_id: str | None = None,
        env_id: str | None = None,
        sink_id: str | None = None,
        fps: int | None = None,
        task_prompt: str | None = None,
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        """Update mutable session settings."""

    @abstractmethod
    def send_control(
        self, dx: float = 0.0, dy: float = 0.0, extra: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send interactive teleoperation command (delta or 3D IK target)."""

    @abstractmethod
    def run_preflight(self) -> dict[str, Any]:
        """Run 6-point hardware/IO preflight gate."""

    @abstractmethod
    def start_recording(self, task_prompt: str | None = None) -> dict[str, Any]:
        """Start isolated writer recording."""

    @abstractmethod
    def stop_recording(self) -> dict[str, Any]:
        """Stop recording and commit staged episode atomically."""

    @abstractmethod
    def update_chaos(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Update C1-C5 fault injection flags."""

    @abstractmethod
    def kill_writer_now(self) -> dict[str, Any]:
        """Trigger immediate C3 SIGKILL on active writer subprocess."""

    @abstractmethod
    def recover_quarantine(self) -> dict[str, Any]:
        """Quarantine orphan staging artifacts and return to IDLE."""

    @abstractmethod
    def discard_last(self) -> dict[str, Any]:
        """Atomically roll back the most recently committed episode."""

    @abstractmethod
    def shutdown(self) -> None:
        """Release owned resources cleanly."""


class LocalSessionBackend(SessionBackend):
    """In-process backend owning a dedicated EdgeSessionController."""

    def __init__(
        self,
        *,
        output_dir: Path,
        adapter_id: str = "synthetic",
        sink_id: str = "lerobot_v21",
        fps: int = 30,
        width: int = 320,
        height: int = 240,
        env_id: str | None = None,
    ) -> None:
        opts = {"env_id": env_id} if env_id else None
        self._ctrl = EdgeSessionController(
            output_dir=output_dir,
            adapter_id=adapter_id,
            sink_id=sink_id,
            fps=fps,
            width=width,
            height=height,
            adapter_options=opts,
        )

    @property
    def mode_label(self) -> str:
        return "in_process"

    def snapshot(self) -> dict[str, Any]:
        return self._ctrl.snapshot()

    def capabilities(self, robodata_cli: str | None) -> dict[str, Any]:
        return {
            "app_version": APP_VERSION,
            "mode": self.mode_label,
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "extras": {
                "web": importlib.util.find_spec("fastapi") is not None,
                "camera": importlib.util.find_spec("cv2") is not None,
                "sim": sim_extra_installed(),
                "mcp": importlib.util.find_spec("mcp") is not None,
            },
            "robodata_cli_path": robodata_cli or "",
            "adapters": [a.to_dict() for a in list_adapters()],
            "sinks": list_sinks(),
        }

    def configure(
        self,
        *,
        adapter_id: str | None = None,
        env_id: str | None = None,
        sink_id: str | None = None,
        fps: int | None = None,
        task_prompt: str | None = None,
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        out_path = validate_output_dir(output_dir) if output_dir else None
        return self._ctrl.configure(
            adapter_id=adapter_id,
            env_id=env_id,
            sink_id=sink_id,
            fps=fps,
            task_prompt=task_prompt,
            output_dir=out_path,
        )

    def send_control(
        self, dx: float = 0.0, dy: float = 0.0, extra: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"dx": float(dx), "dy": float(dy)}
        if extra:
            payload.update(extra)
        self._ctrl.send_control_input(payload)
        return {"ok": True, **payload}

    def run_preflight(self) -> dict[str, Any]:
        rep = self._ctrl.run_preflight()
        return {"preflight": rep.to_dict(), "state": self._ctrl.state.value}

    def start_recording(self, task_prompt: str | None = None) -> dict[str, Any]:
        return self._ctrl.start_recording(task_prompt=task_prompt)

    def stop_recording(self) -> dict[str, Any]:
        return self._ctrl.stop_recording()

    def update_chaos(self, patch: dict[str, Any]) -> dict[str, Any]:
        return {"chaos": self._ctrl.update_chaos(patch)}

    def kill_writer_now(self) -> dict[str, Any]:
        return self._ctrl.trigger_writer_kill_now()

    def recover_quarantine(self) -> dict[str, Any]:
        return self._ctrl.recover_quarantine()

    def discard_last(self) -> dict[str, Any]:
        return self._ctrl.discard_last()

    def shutdown(self) -> None:
        self._ctrl.shutdown()


def apply_session_and_sim_control(
    backend: SessionBackend,
    *,
    cfg_kwargs: dict[str, Any],
    control_dx: float | None,
    control_dy: float | None,
    extra: dict[str, Any],
) -> tuple[dict[str, Any], str | None]:
    """Apply session configuration and guarded simulation-only teleop commands."""
    has_cfg = any(v is not None for v in cfg_kwargs.values())
    snap = backend.configure(**cfg_kwargs) if has_cfg else backend.snapshot()
    if control_dx is None and control_dy is None and not extra:
        return snap, None
    blocked_reason = guard_sim_teleop_target(snap)
    if blocked_reason is not None:
        return snap, blocked_reason
    backend.send_control(float(control_dx or 0.0), float(control_dy or 0.0), extra=extra)
    return snap, None


def _wait_recording_window(
    backend: SessionBackend,
    duration_s: float,
    poll_interval_s: float = 0.2,
) -> tuple[bool, dict[str, Any]]:
    """Poll session state during a timed recording so crashes or manual stops exit early."""
    deadline = time.monotonic() + duration_s
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0.0:
            return False, backend.snapshot()
        time.sleep(min(poll_interval_s, remaining))
        cur = backend.snapshot()
        if cur.get("state") not in ("RECORDING", "DEGRADED"):
            return True, cur


def record_timed_episode(
    backend: SessionBackend,
    *,
    duration_s: float,
    task_prompt: str | None = None,
    auto_preflight: bool = True,
) -> dict[str, Any]:
    """Run a bounded-duration recording cycle and exit early on crash or manual stop."""
    clamped = max(0.3, min(60.0, float(duration_s)))
    snap = backend.snapshot()
    if auto_preflight and snap.get("state") != "ARMED":
        pf = backend.run_preflight()
        if not pf.get("preflight", {}).get("passed", False):
            return {"ok": False, "stage": "preflight", **pf}
    started = backend.start_recording(task_prompt=task_prompt)
    aborted, cur_snap = _wait_recording_window(backend, clamped)
    if aborted:
        return {
            "ok": False,
            "aborted": True,
            "stage": "recording",
            "state": cur_snap.get("state"),
            "duration_s": clamped,
            "output_dir": cur_snap.get("output_dir"),
            "started": started,
            "recent_incidents": (cur_snap.get("incidents") or [])[-5:],
        }
    stopped = backend.stop_recording()
    return {
        "ok": bool(stopped.get("ok")),
        "duration_s": clamped,
        "output_dir": backend.snapshot().get("output_dir"),
        "started": started,
        "result": stopped,
    }
