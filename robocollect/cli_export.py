"""CLI handler for `robocollect export --v3`."""

from __future__ import annotations

import argparse
import json
import sys

from .export import export_dataset_v3


def run_export_command(args: argparse.Namespace) -> int:
    """Validate and export a RoboCollect v2.1 dataset to LeRobotDataset v3.0."""
    if not args.v3:
        print("Specify --v3 to export LeRobotDataset v3.0 format", file=sys.stderr)
        return 2
    report = export_dataset_v3(
        args.dataset_dir,
        args.output_dir,
        exclude_red=bool(args.exclude_red),
        exclude_filled=bool(args.exclude_filled),
        overwrite=bool(args.overwrite),
    )
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    elif report.ok:
        print(
            f"Exported {report.episodes_exported} episode(s) ({report.total_frames} frames) "
            f"to LeRobot v3.0 at {report.output_dir}"
        )
    else:
        print(f"Export failed: {report.error}", file=sys.stderr)
    return 0 if report.ok else 1
