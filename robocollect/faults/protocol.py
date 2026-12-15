"""Composable FaultHook base class and FaultPipeline decoupling chaos from capture loop."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..adapters.protocol import CapturedStep


@dataclass
class FaultStepOutcome:
    """Structured side effects produced by fault hooks for a single capture tick."""

    camera_dropped: bool = False
    kill_writer_now: bool = False
    timestamp_shift_s: float = 0.0
    incidents: list[tuple[str, str]] = field(default_factory=list)


class FaultHook:
    """Base hook allowing composable fault injection without branching inside capture engine."""

    def on_run_start(self) -> None:
        """Reset per-episode hook state when a recording starts."""

    def preflight_flags(self) -> dict[str, bool]:
        """Return optional preflight fault overrides."""
        return {}

    def on_step(self, step: CapturedStep, step_index: int, outcome: FaultStepOutcome) -> None:
        """Mutate step or record fault side effects for one capture tick."""
        _ = (step, step_index, outcome)


class FaultPipeline:
    """Runs an ordered chain of FaultHooks across preflight and step capture."""

    def __init__(self, hooks: list[FaultHook] | None = None) -> None:
        self._hooks: list[FaultHook] = list(hooks or [])

    def add_hook(self, hook: FaultHook) -> None:
        self._hooks.append(hook)

    def reset_for_run(self) -> None:
        for hook in self._hooks:
            hook.on_run_start()

    def preflight_overrides(self) -> dict[str, bool]:
        merged: dict[str, bool] = {}
        for hook in self._hooks:
            for key, val in hook.preflight_flags().items():
                if val:
                    merged[key] = True
        return merged

    def apply_step(self, step: CapturedStep, step_index: int) -> FaultStepOutcome:
        outcome = FaultStepOutcome()
        for hook in self._hooks:
            hook.on_step(step, step_index, outcome)
        return outcome

    def summary(self) -> list[dict[str, Any]]:
        return [{"hook": type(h).__name__} for h in self._hooks]
