"""Mutable session configuration state and SinkJobConfig builder."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapters.protocol import HardwareAdapter
from ..adapters.registry import create_adapter
from ..preflight import compute_config_fingerprint
from ..sinks.protocol import DatasetSink, SinkJobConfig
from ..sinks.registry import create_sink
from .drop_policy import DropPolicy
from .paths import SessionPaths


@dataclass
class SessionConfig:
    """Mutable runtime settings owned by an EdgeSessionController."""

    paths: SessionPaths
    fps: int
    width: int
    height: int
    task_prompt: str
    queue_capacity: int
    adapter_options: dict[str, Any] = field(default_factory=dict)
    strict_calib_sync: bool = False
    drop_fill_max_ratio: float = 0.01
    drop_fill_max_gap: int = 2

    def drop_policy(self) -> DropPolicy:
        """Frame-drop fill/reject thresholds handed to the writer subprocess."""
        return DropPolicy(
            max_ratio=max(0.0, float(self.drop_fill_max_ratio)),
            max_gap=max(0, int(self.drop_fill_max_gap)),
        )

    def create_adapter(self, adapter_id: str) -> HardwareAdapter:
        adapter = create_adapter(
            adapter_id,
            fps=self.fps,
            width=self.width,
            height=self.height,
            options=self.adapter_options,
        )
        if adapter.info().available:
            adapter.open()
        return adapter

    def apply_patch(
        self,
        *,
        current_adapter: HardwareAdapter,
        current_sink: DatasetSink,
        adapter_id: str | None = None,
        sink_id: str | None = None,
        fps: int | None = None,
        task_prompt: str | None = None,
        output_dir: Path | None = None,
        env_id: str | None = None,
        strict_calib_sync: bool | None = None,
    ) -> tuple[HardwareAdapter, DatasetSink, bool]:
        """Apply partial updates and return ``(adapter, sink, hardware_changed)``."""
        recreate, hw_changed = False, False
        target_adapter_id = current_adapter.info().adapter_id
        if adapter_id is not None and adapter_id != target_adapter_id:
            target_adapter_id = adapter_id
            recreate, hw_changed = True, True
        if env_id is not None and env_id != self.adapter_options.get("env_id"):
            self.adapter_options["env_id"] = env_id
            recreate, hw_changed = True, True
        if fps is not None and int(fps) != self.fps:
            self.fps = max(5, min(60, int(fps)))
            recreate, hw_changed = True, True
        sink = current_sink
        if sink_id is not None and sink_id != current_sink.sink_id:
            sink = create_sink(sink_id)
            hw_changed = True
        if task_prompt is not None:
            self.task_prompt = task_prompt.strip() or "default_task"
        if output_dir is not None:
            self.paths = SessionPaths.from_raw(output_dir)
            self.paths.ensure_root()
            hw_changed = True
        if strict_calib_sync is not None and bool(strict_calib_sync) != self.strict_calib_sync:
            self.strict_calib_sync = bool(strict_calib_sync)
            hw_changed = True

        adapter = current_adapter
        if recreate:
            current_adapter.close()
            adapter = self.create_adapter(target_adapter_id)
        return adapter, sink, hw_changed

    def build_sink_job(
        self,
        *,
        adapter: HardwareAdapter,
        sink: DatasetSink,
    ) -> tuple[str, SinkJobConfig]:
        """Allocate the next episode and build an immutable writer job descriptor."""
        alloc = sink.next_allocation(self.paths.root, self.task_prompt)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        run_id = f"run_{stamp}_{uuid.uuid4().hex[:6]}"
        sink_cls = type(sink)
        factory_path = f"{sink_cls.__module__}:{sink_cls.__qualname__}"
        job = SinkJobConfig(
            sink_id=sink.sink_id,
            run_id=run_id,
            dataset_root=str(self.paths.root),
            staging_dir=str(self.paths.run_staging_dir(run_id)),
            adapter_info=adapter.info(),
            allocation=alloc,
            task_prompt=self.task_prompt,
            sink_factory_path=factory_path,
        )
        return run_id, job

    def fingerprint(self, *, adapter: HardwareAdapter, sink: DatasetSink) -> str:
        """Compute the hardware/IO preflight binding fingerprint."""
        info = adapter.info()
        return compute_config_fingerprint(
            adapter_id=info.adapter_id,
            fps=info.fps,
            output_dir=self.paths.root,
            camera_keys=tuple(c.key for c in info.cameras),
            sink_id=sink.sink_id,
        )

