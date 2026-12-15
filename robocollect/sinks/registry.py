"""Pluggable DatasetSink registry with importlib.metadata entry_points discovery."""

from __future__ import annotations

import importlib.metadata
from collections.abc import Callable
from typing import Any

from .lerobot_v21_sink import LeRobotV21Sink
from .protocol import DatasetSink

SINK_ENTRY_POINT_GROUP = "robocollect.sinks"

SinkFactory = Callable[[], DatasetSink]


class SinkRegistry:
    """Extensible registry mapping sink_id -> DatasetSink factory."""

    def __init__(self) -> None:
        self._factories: dict[str, SinkFactory] = {}
        self._entry_points_loaded = False
        self.register("lerobot_v21", LeRobotV21Sink)

    def _discover_entry_points(self) -> None:
        if self._entry_points_loaded:
            return
        self._entry_points_loaded = True
        for ep in importlib.metadata.entry_points(group=SINK_ENTRY_POINT_GROUP):
            registrar = ep.load()
            if callable(registrar):
                registrar(self)

    def register(self, sink_id: str, factory: SinkFactory) -> None:
        self._factories[sink_id] = factory

    def unregister(self, sink_id: str) -> None:
        self._factories.pop(sink_id, None)

    def create(self, sink_id: str = "lerobot_v21") -> DatasetSink:
        self._discover_entry_points()
        factory = self._factories.get(sink_id)
        if factory is None:
            raise ValueError(f"Unknown sink_id: {sink_id!r}")
        return factory()

    def list_all(self) -> list[dict[str, Any]]:
        self._discover_entry_points()
        result: list[dict[str, Any]] = []
        for sid, factory in self._factories.items():
            inst = factory()
            result.append({"sink_id": sid, "label": inst.label})
        return result


SINK_REGISTRY = SinkRegistry()


def create_sink(sink_id: str = "lerobot_v21") -> DatasetSink:
    """Instantiate a registered DatasetSink."""
    return SINK_REGISTRY.create(sink_id)


def list_sinks() -> list[dict[str, Any]]:
    """List descriptors for all registered storage sinks."""
    return SINK_REGISTRY.list_all()
