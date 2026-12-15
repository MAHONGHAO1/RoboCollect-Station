"""Loopback HTTP proxy backend attaching MCP to a live `robocollect serve` cockpit."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ..version import APP_VERSION
from .backend import SessionBackend


def _validate_attach_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid --attach URL: {url!r}")
    host = (parsed.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError(f"--attach only permits loopback hosts, got {host!r}")
    return url.rstrip("/")


class RemoteHttpBackend(SessionBackend):
    """Loopback HTTP proxy backend driving a live `robocollect serve` cockpit."""

    def __init__(self, base_url: str, *, timeout_s: float = 45.0) -> None:
        self._base_url = _validate_attach_url(base_url)
        self._timeout_s = float(timeout_s)

    @property
    def mode_label(self) -> str:
        return f"attached:{self._base_url}"

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        url = f"{self._base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(body).get("detail", body)
            except ValueError:
                detail = body
            raise RuntimeError(f"Live server HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Cannot reach live server at {self._base_url}: {exc}") from exc

    def snapshot(self) -> dict[str, Any]:
        result: dict[str, Any] = self._request("GET", "/api/state")
        return result

    def capabilities(self, robodata_cli: str | None) -> dict[str, Any]:
        return {
            "app_version": APP_VERSION,
            "mode": self.mode_label,
            "robodata_cli_path": robodata_cli or "",
            "adapters": self._request("GET", "/api/adapters"),
            "sinks": self._request("GET", "/api/sinks"),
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
        body = {
            k: v
            for k, v in {
                "adapter_id": adapter_id,
                "env_id": env_id,
                "sink_id": sink_id,
                "fps": fps,
                "task_prompt": task_prompt,
                "output_dir": output_dir,
            }.items()
            if v is not None
        }
        result: dict[str, Any] = self._request("POST", "/api/config", body)
        return result

    def send_control(
        self, dx: float = 0.0, dy: float = 0.0, extra: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"dx": dx, "dy": dy}
        if extra:
            payload.update(extra)
        result: dict[str, Any] = self._request("POST", "/api/control", payload)
        return result

    def run_preflight(self) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/api/preflight", {})
        return result

    def start_recording(self, task_prompt: str | None = None) -> dict[str, Any]:
        body = {"task_prompt": task_prompt} if task_prompt else {}
        result: dict[str, Any] = self._request("POST", "/api/recording/start", body)
        return result

    def stop_recording(self) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/api/recording/stop", {})
        return result

    def update_chaos(self, patch: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/api/chaos", patch)
        return result

    def kill_writer_now(self) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/api/chaos/kill-writer", {})
        return result

    def recover_quarantine(self) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/api/recovery", {})
        return result

    def discard_last(self) -> dict[str, Any]:
        result: dict[str, Any] = self._request("POST", "/api/recording/discard-last", {})
        return result

    def shutdown(self) -> None:
        return None
