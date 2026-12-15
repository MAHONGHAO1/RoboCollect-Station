"""End-to-end verification that external adapter and sink plugins work with zero core edits."""

from __future__ import annotations

import json
import time
from pathlib import Path

from examples.custom_adapter_plugin import register_adapter
from examples.custom_jsonl_sink import register_sink
from robocollect.adapters.registry import ADAPTER_REGISTRY
from robocollect.engine.session import EdgeSessionController
from robocollect.sinks.registry import SINK_REGISTRY


def test_external_adapter_and_sink_plugins_end_to_end(tmp_path: Path) -> None:
    register_adapter(ADAPTER_REGISTRY)
    register_sink(SINK_REGISTRY)
    ctrl: EdgeSessionController | None = None
    try:
        ds_dir = tmp_path / "custom_plugin_session"
        ctrl = EdgeSessionController(
            output_dir=ds_dir,
            adapter_id="demo_six_dof",
            sink_id="custom_jsonl",
            fps=20,
            width=160,
            height=120,
            task_prompt="plugin_e2e_task",
        )
        pf = ctrl.run_preflight()
        assert pf.passed is True, pf.to_dict()

        started = ctrl.start_recording()
        assert started["episode_index"] == 0
        time.sleep(0.55)
        result = ctrl.stop_recording()
        assert result["ok"] is True, result
        frames = int(result["frames_written"])
        assert frames >= 6

        jsonl_file = ds_dir / "jsonl_episodes" / "episode_000000.jsonl"
        assert jsonl_file.is_file()
        rows = [json.loads(ln) for ln in jsonl_file.read_text(encoding="utf-8").splitlines() if ln]
        assert len(rows) == frames
        assert len(rows[0]["state"]) == 6
        assert rows[0]["cameras"] == ["observation.images.wrist"]

        snap = ctrl.snapshot()
        assert snap["sink_id"] == "custom_jsonl"
        assert snap["adapter"]["adapter_id"] == "demo_six_dof"
        assert len(snap["episodes"]) == 1

        disc = ctrl.discard_last()
        assert disc["discarded"] is True
        assert not jsonl_file.exists()
    finally:
        if ctrl is not None:
            ctrl.shutdown()
        ADAPTER_REGISTRY.unregister("demo_six_dof")
        SINK_REGISTRY.unregister("custom_jsonl")
