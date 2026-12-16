"""W0 acceptance: the dataset invariant checker itself (robocollect.verify + `robocollect verify`).

Builds a tiny real dataset through EdgeSessionController once, then copies it per test and
applies exactly one corruption, asserting the exact issue code(s) the contract prescribes.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
from typing import Any

import pytest
from _acceptance_helpers import (
    CAMERAS,
    STAGING,
    copy_dataset,
    episodes,
    make_controller,
    parquet_rel,
    read_json,
    read_jsonl,
    record_episode,
    reencode_video,
    rewrite_parquet,
    sha256,
    video_rel,
    write_json,
    write_jsonl,
)

from robocollect.cli import main as cli_main
from robocollect.verify import VerifyIssue, VerifyReport, verify_dataset

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def golden(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two committed episodes with two different tasks (task_index 0 and 1)."""
    root = tmp_path_factory.mktemp("w0_golden") / "ds"
    ctrl = make_controller(root)
    try:
        for i, task in enumerate(("w0_task_a", "w0_task_b")):
            res = record_episode(ctrl, seconds=0.35, task=task)
            assert res.get("ok"), res
            assert res["receipt"]["episode_index"] == i
    finally:
        ctrl.shutdown()
    return root


@pytest.fixture()
def ds(golden: Path, tmp_path: Path) -> Path:
    return copy_dataset(golden, tmp_path / "ds")


def _codes(report: VerifyReport) -> set[str]:
    return {issue.code for issue in report.issues}


def _issues(report: VerifyReport, code: str) -> list[VerifyIssue]:
    return [issue for issue in report.issues if issue.code == code]


def _length(root: Path, ep: int) -> int:
    return int(episodes(root)[ep]["length"])


# --------------------------------------------------------------------------- clean baselines


@pytest.mark.parametrize("decode_videos", [True, False])
def test_fresh_dataset_is_clean(ds: Path, decode_videos: bool) -> None:
    report = verify_dataset(ds, decode_videos=decode_videos)
    assert report.ok is True, report.to_dict()
    assert report.issues == []
    assert report.warnings == []


def test_report_to_dict_is_json_serializable(ds: Path) -> None:
    (ds / "data" / "chunk-000" / "stray.bin").write_bytes(b"x")
    payload = verify_dataset(ds).to_dict()
    json.dumps(payload)
    assert payload["ok"] is False
    assert isinstance(payload["issues"], list) and isinstance(payload["warnings"], list)
    issue = payload["issues"][0]
    assert set(issue) >= {"code", "episode_index", "detail"}
    assert issue["code"] == "orphan_file"


def test_empty_directory_is_ok(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    report = verify_dataset(empty)
    assert report.ok, report.to_dict()
    assert report.warnings == []


def test_missing_root_reports_info_missing(tmp_path: Path) -> None:
    assert _codes(verify_dataset(tmp_path / "does_not_exist")) == {"info_missing"}


# --------------------------------------------------------------------------- metadata


def test_info_json_deleted(ds: Path) -> None:
    (ds / "meta" / "info.json").unlink()
    assert _codes(verify_dataset(ds, check_hashes=False)) == {"info_missing"}


def test_info_json_unreadable(ds: Path) -> None:
    (ds / "meta" / "info.json").write_text("{not json", encoding="utf-8")
    assert _codes(verify_dataset(ds, check_hashes=False)) == {"info_missing"}


@pytest.mark.parametrize(
    "field", ["total_episodes", "total_frames", "total_videos", "total_tasks", "splits"]
)
def test_info_totals_mismatch(ds: Path, field: str) -> None:
    info_path = ds / "meta" / "info.json"
    info = read_json(info_path)
    if field == "splits":
        info["splits"] = {"train": "0:7"}
    else:
        info[field] = int(info[field]) + 1
    write_json(info_path, info)
    assert _codes(verify_dataset(ds, check_hashes=False)) == {"info_totals_mismatch"}
    # the manifest also notices the edited meta file
    assert _codes(verify_dataset(ds)) == {"info_totals_mismatch", "hash_mismatch"}


def test_episode_index_gap(ds: Path) -> None:
    path = ds / "meta" / "episodes.jsonl"
    rows = read_jsonl(path)
    write_jsonl(path, [rows[1], rows[0]])
    assert "episode_index_gap" in _codes(verify_dataset(ds, check_hashes=False))


def test_episode_index_not_starting_at_zero(ds: Path) -> None:
    path = ds / "meta" / "episodes.jsonl"
    rows = read_jsonl(path)
    rows[1]["episode_index"] = 5
    write_jsonl(path, rows)
    report = verify_dataset(ds, check_hashes=False)
    assert "episode_index_gap" in _codes(report)
    assert not report.ok


def test_stats_missing(ds: Path) -> None:
    path = ds / "meta" / "episodes_stats.jsonl"
    rows = [r for r in read_jsonl(path) if r["episode_index"] != 1]
    write_jsonl(path, rows)
    report = verify_dataset(ds, check_hashes=False)
    assert _codes(report) == {"stats_missing"}
    assert [i.episode_index for i in report.issues] == [1]


# --------------------------------------------------------------------------- parquet


def test_parquet_missing(ds: Path) -> None:
    (ds / parquet_rel(1)).unlink()
    report = verify_dataset(ds, check_hashes=False)
    assert _codes(report) == {"parquet_missing"}
    assert report.issues[0].episode_index == 1
    # with hashes on, the stale manifest entry is also reported
    assert _codes(verify_dataset(ds)) == {"parquet_missing", "hash_mismatch"}


def test_length_mismatch_from_episodes_jsonl(ds: Path) -> None:
    path = ds / "meta" / "episodes.jsonl"
    rows = read_jsonl(path)
    rows[1]["length"] = int(rows[1]["length"]) + 1
    write_jsonl(path, rows)
    info_path = ds / "meta" / "info.json"
    info = read_json(info_path)
    info["total_frames"] = sum(int(r["length"]) for r in rows)
    write_json(info_path, info)
    report = verify_dataset(ds, check_hashes=False)
    assert _codes(report) == {"length_mismatch", "video_length_mismatch"}
    assert {i.episode_index for i in report.issues} == {1}


def test_episode_index_column_wrong(ds: Path) -> None:
    def mutate(cols: dict[str, list[Any]]) -> None:
        cols["episode_index"] = [7] * len(cols["episode_index"])

    rewrite_parquet(ds / parquet_rel(0), mutate)
    report = verify_dataset(ds, check_hashes=False)
    assert _codes(report) == {"frame_index_invalid"}
    assert report.issues[0].episode_index == 0


def test_frame_index_not_contiguous(ds: Path) -> None:
    def mutate(cols: dict[str, list[Any]]) -> None:
        cols["frame_index"][3] = 99

    rewrite_parquet(ds / parquet_rel(1), mutate)
    assert _codes(verify_dataset(ds, check_hashes=False)) == {"frame_index_invalid"}


def test_global_index_not_contiguous(ds: Path) -> None:
    def mutate(cols: dict[str, list[Any]]) -> None:
        cols["index"] = [v + 1 for v in cols["index"]]

    rewrite_parquet(ds / parquet_rel(1), mutate)
    report = verify_dataset(ds, check_hashes=False)
    assert _codes(report) == {"global_index_invalid"}
    assert report.issues[0].episode_index == 1


def test_task_index_unknown(ds: Path) -> None:
    def mutate(cols: dict[str, list[Any]]) -> None:
        cols["task_index"] = [99] * len(cols["task_index"])

    rewrite_parquet(ds / parquet_rel(0), mutate)
    assert _codes(verify_dataset(ds, check_hashes=False)) == {"task_index_invalid"}


def test_timestamp_shift_breaks_grid(ds: Path) -> None:
    def mutate(cols: dict[str, list[Any]]) -> None:
        cols["timestamp"][5] = cols["timestamp"][5] + 0.01

    rewrite_parquet(ds / parquet_rel(0), mutate)
    report = verify_dataset(ds, check_hashes=False)
    assert _codes(report) == {"timestamp_grid"}
    assert report.issues[0].episode_index == 0


def test_timestamp_within_tolerance_is_ok(ds: Path) -> None:
    def mutate(cols: dict[str, list[Any]]) -> None:
        cols["timestamp"][5] = cols["timestamp"][5] + 5e-5

    rewrite_parquet(ds / parquet_rel(0), mutate)
    assert verify_dataset(ds, check_hashes=False).ok


def test_dropped_frame_style_drift_is_detected(ds: Path) -> None:
    """The known pre-W1 bug: a lost step leaves a timestamp hole while frame_index stays dense."""

    def mutate(cols: dict[str, list[Any]]) -> None:
        dt = 1.0 / 30.0
        cols["timestamp"] = [round((i + (1 if i >= 4 else 0)) * dt, 6) for i in range(len(cols["timestamp"]))]

    rewrite_parquet(ds / parquet_rel(1), mutate)
    assert _codes(verify_dataset(ds, check_hashes=False)) == {"timestamp_grid"}


# --------------------------------------------------------------------------- videos


def test_video_missing(ds: Path) -> None:
    (ds / video_rel(CAMERAS[1], 0)).unlink()
    report = verify_dataset(ds, check_hashes=False)
    assert _codes(report) == {"video_missing"}
    assert report.issues[0].episode_index == 0


def test_video_truncated_bytes(ds: Path) -> None:
    path = ds / video_rel(CAMERAS[0], 1)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])
    for decode in (True, False):
        report = verify_dataset(ds, decode_videos=decode, check_hashes=False)
        assert _codes(report) == {"video_length_mismatch"}, (decode, report.to_dict())


@pytest.mark.parametrize("decode_videos", [True, False])
def test_video_with_fewer_frames(ds: Path, tmp_path: Path, decode_videos: bool) -> None:
    path = ds / video_rel(CAMERAS[0], 0)
    reencode_video(path, _length(ds, 0) - 1, tmp_path / "scratch")
    report = verify_dataset(ds, decode_videos=decode_videos, check_hashes=False)
    assert _codes(report) == {"video_length_mismatch"}
    assert report.issues[0].episode_index == 0


# --------------------------------------------------------------------------- filesystem


@pytest.mark.parametrize(
    "rel",
    [
        "data/chunk-000/episode_000099.parquet",
        f"videos/chunk-000/{CAMERAS[0]}/episode_000002.mp4",
        "videos/stray.txt",
    ],
)
def test_orphan_file(ds: Path, rel: str) -> None:
    target = ds / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((ds / parquet_rel(0)).read_bytes())
    report = verify_dataset(ds)
    assert _codes(report) == {"orphan_file"}
    assert rel in report.issues[0].detail


def test_hash_mismatch_on_changed_file_bytes(ds: Path) -> None:
    path = ds / parquet_rel(0)
    before = sha256(path)
    rewrite_parquet(path, None, compression="none")  # same rows, different bytes
    assert sha256(path) != before
    report = verify_dataset(ds)
    assert _codes(report) == {"hash_mismatch"}
    assert [i.episode_index for i in report.issues] == [0]
    assert verify_dataset(ds, check_hashes=False).ok


def test_hash_mismatch_on_flipped_byte_in_meta(ds: Path) -> None:
    path = ds / "meta" / "tasks.jsonl"
    raw = path.read_bytes()
    assert b"w0_task_a" in raw
    path.write_bytes(raw.replace(b"w0_task_a", b"w0_task_A"))  # one flipped byte, still valid
    report = verify_dataset(ds)
    assert _codes(report) == {"hash_mismatch"}
    assert [i.episode_index for i in report.issues] == [None]


def test_hash_mismatch_when_referenced_file_absent_from_manifest(ds: Path) -> None:
    mpath = ds / "sha256sums.json"
    manifest = read_json(mpath)
    del manifest[video_rel(CAMERAS[1], 1)]
    write_json(mpath, manifest)
    report = verify_dataset(ds)
    assert _codes(report) == {"hash_mismatch"}
    assert [i.episode_index for i in report.issues] == [1]


def test_hash_mismatch_when_manifest_missing(ds: Path) -> None:
    (ds / "sha256sums.json").unlink()
    assert _codes(verify_dataset(ds)) == {"hash_mismatch"}
    assert verify_dataset(ds, check_hashes=False).ok


def test_staging_leftover_is_warning_only(ds: Path) -> None:
    (ds / STAGING).mkdir(exist_ok=True)
    assert verify_dataset(ds).warnings == []  # empty staging root is fine
    run = ds / STAGING / "run_leftover"
    run.mkdir()
    (run / "wal.json").write_text('{"status": "writing"}', encoding="utf-8")
    report = verify_dataset(ds)
    assert report.ok is True
    assert [w.code for w in report.warnings] == ["staging_leftover"]


# --------------------------------------------------------------------------- CLI


def test_cli_verify_exit_codes_and_json(ds: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["verify", str(ds), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True and payload["issues"] == []

    assert cli_main(["verify", str(ds), "--fast"]) == 0
    capsys.readouterr()

    (ds / parquet_rel(1)).unlink()
    assert cli_main(["verify", str(ds), "--json", "--fast"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "parquet_missing" in {i["code"] for i in payload["issues"]}

    assert cli_main(["verify", str(ds)]) == 1
    assert "parquet_missing" in capsys.readouterr().out


# --------------------------------------------------------------------------- layering


def test_verify_package_is_independent_of_engine_web_mcp() -> None:
    forbidden = ("engine", "web", "mcp_server", "cli", "faults", "sinks")
    pkg = REPO_ROOT / "robocollect" / "verify"
    files = sorted(pkg.glob("*.py"))
    assert files, "robocollect/verify package missing"
    violations: list[str] = []
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [("." * node.level) + (node.module or "")]
            for mod in mods:
                parts = mod.lstrip(".").split(".")
                rel_top = parts[0] if mod.startswith("..") else ""
                abs_top = parts[1] if parts[0] == "robocollect" and len(parts) > 1 else ""
                if rel_top in forbidden or abs_top in forbidden:
                    violations.append(f"{path.name}: {mod}")
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 300, path.name
    assert not violations, violations
    assert os.path.isdir(pkg)
