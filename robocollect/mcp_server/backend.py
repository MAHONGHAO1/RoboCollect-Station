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


def _validate_output_dir(raw: str) -> Path:
    text = raw.strip()
    if not text or text.startswith("\\\\") or text.startswith("//"):
        raise ValueError("UNC or empty output_dir paths are rejected")
    if ".." in Path(text).parts:
        raise ValueError("Parent traversal '..' in output_dir is not allowed")
    return SessionPaths.from_raw(Path(text)).root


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
        out_path = _validate_output_dir(output_dir) if output_dir else None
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


def record_timed_episode(
    backend: SessionBackend,
    *,
    duration_s: float,
    task_prompt: str | None = None,
    auto_preflight: bool = True,
) -> dict[str, Any]:
    """Run a bounded-duration recording cycle and always stop + commit cleanly."""
    clamped = max(0.3, min(60.0, float(duration_s)))
    snap = backend.snapshot()
    if auto_preflight and snap.get("state") != "ARMED":
        pf = backend.run_preflight()
        if not pf.get("preflight", {}).get("passed", False):
            return {"ok": False, "stage": "preflight", **pf}
    started = backend.start_recording(task_prompt=task_prompt)
    time.sleep(clamped)
    stopped = backend.stop_recording()
    return {
        "ok": bool(stopped.get("ok")),
        "duration_s": clamped,
        "output_dir": backend.snapshot().get("output_dir"),
        "started": started,
        "result": stopped,
    }
