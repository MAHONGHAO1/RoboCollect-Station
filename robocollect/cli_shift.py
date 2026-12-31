"""CLI adapter option helpers and continuous shift capture subcommand (`robocollect shift`)."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path
from typing import Any

from .adapters.lerobot_robot.camera_bridge import import_lerobot_camera_config
from .engine.loop_runner import ShiftCommand, ShiftLoopConfig, ShiftLoopRunner
from .engine.session import EdgeSessionController


def parse_adapter_options(args: argparse.Namespace) -> dict[str, Any] | None:
    """Build ``adapter_options`` dict from shared CLI flags (env, robot type, cameras)."""
    opts: dict[str, Any] = {}
    env_id = getattr(args, "env_id", None)
    if env_id:
        opts["env_id"] = str(env_id)
    robot_type = getattr(args, "robot_type", None)
    if robot_type:
        opts["robot_type"] = str(robot_type)
    raw_cams = getattr(args, "robot_cameras", None)
    if raw_cams:
        opts["cameras"] = import_lerobot_camera_config(str(raw_cams))
    return opts or None


def add_robot_option_flags(parser: argparse.ArgumentParser) -> None:
    """Attach optional real-robot / camera configuration flags to record/serve/shift parsers."""
    parser.add_argument(
        "--robot-type", default=None, help="LeRobot robot type (e.g. so101_follower)"
    )
    parser.add_argument(
        "--robot-cameras",
        default=None,
        help="LeRobot camera dict string (JSON/draccus/Python literal)",
    )


def register_shift_subparser(sub: Any) -> None:
    """Register `robocollect shift` continuous real-robot shift capture command."""
    p_sh = sub.add_parser("shift", help="Continuous multi-episode capture loop with prewarm")
    p_sh.add_argument("--output-dir", type=Path, default=Path("./robocollect_shift"))
    p_sh.add_argument("--adapter", default="synthetic")
    p_sh.add_argument("--env-id", default=None)
    p_sh.add_argument("--sink", default="lerobot_v21")
    p_sh.add_argument("--fps", type=int, default=30)
    p_sh.add_argument("--width", type=int, default=640)
    p_sh.add_argument("--height", type=int, default=480)
    p_sh.add_argument("--episodes", type=int, default=10)
    p_sh.add_argument("--episode-time", type=float, default=20.0)
    p_sh.add_argument("--reset-time", type=float, default=3.0)
    p_sh.add_argument("--task", default="real_teleop_task")
    p_sh.add_argument("--no-prewarm", action="store_true")
    p_sh.add_argument("--json", action="store_true")
    add_robot_option_flags(p_sh)
    p_sh.set_defaults(handler=run_shift_command)


def _start_tty_hotkey_thread(runner: ShiftLoopRunner, stop_evt: threading.Event) -> None:
    if sys.platform != "win32" or not sys.stdin.isatty():
        return
    import msvcrt

    def _listen() -> None:
        while not stop_evt.is_set():
            if not msvcrt.kbhit():
                stop_evt.wait(0.05)
                continue
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                ext = msvcrt.getwch()
                if ext == "M":
                    runner.push_command(ShiftCommand.FINISH_EARLY)
                elif ext == "K":
                    runner.push_command(ShiftCommand.DISCARD_RETRY)
            elif ch == "\r":
                runner.push_command(ShiftCommand.APPROVE_OVERRIDE)
            elif ch in ("\x1b", "q", "Q"):
                runner.push_command(ShiftCommand.STOP_SHIFT)
                return

    threading.Thread(target=_listen, name="rc-shift-keys", daemon=True).start()


def run_shift_command(args: argparse.Namespace) -> int:
    """Execute continuous multi-episode capture with writer pre-spawn and hotkey control."""
    ctrl = EdgeSessionController(
        output_dir=args.output_dir,
        adapter_id=args.adapter,
        sink_id=args.sink,
        fps=int(args.fps),
        width=int(args.width),
        height=int(args.height),
        task_prompt=args.task,
        adapter_options=parse_adapter_options(args),
    )
    stop_evt = threading.Event()
    try:
        cfg = ShiftLoopConfig(
            num_episodes=max(1, int(args.episodes)),
            episode_time_s=max(0.25, float(args.episode_time)),
            reset_time_s=max(0.0, float(args.reset_time)),
            task_prompt=str(args.task),
            prewarm_writer=not bool(args.no_prewarm),
        )

        def _on_evt(kind: str, payload: dict[str, Any]) -> None:
            if not args.json:
                print(f"[shift] {kind}: {payload}", flush=True)

        runner = ShiftLoopRunner(ctrl, cfg, on_event=_on_evt)
        if not args.json:
            _start_tty_hotkey_thread(runner, stop_evt)
        report = runner.run()
        if args.json:
            print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(
                f"Shift complete: {report.committed_episodes}/{report.target_episodes} committed "
                f"(discarded={report.discarded_episodes}, prewarmed={report.prewarmed_starts})"
            )
        return 0 if report.committed_episodes >= 1 and not report.stopped_early else (
            0 if report.committed_episodes == report.target_episodes else 1
        )
    finally:
        stop_evt.set()
        ctrl.shutdown()
