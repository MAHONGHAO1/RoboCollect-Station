"""CLI handler for zero-intrusion Companion Watch Mode (`robocollect watch`)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import socket
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

from .version import APP_VERSION, DEFAULT_PORT
from .watch import CompanionWatchController


def register_watch_subparser(sub: Any) -> None:
    """Register `robocollect watch` zero-intrusion read-only companion monitor."""
    p_watch = sub.add_parser("watch", help="Zero-intrusion read-only companion QC monitor")
    p_watch.add_argument("watch_dir", type=Path)
    p_watch.add_argument("--state-dir", type=Path, default=None)
    p_watch.add_argument("--stable-ms", type=float, default=400.0)
    p_watch.add_argument("--host", default="127.0.0.1")
    p_watch.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_watch.add_argument("--headless", action="store_true")
    p_watch.add_argument("--once", action="store_true")
    p_watch.add_argument("--json", action="store_true")
    p_watch.add_argument("--no-browser", action="store_true")
    p_watch.set_defaults(handler=run_watch_command)


def _format_cli_report(rep: dict[str, object]) -> str:
    light = str(rep.get("light", "green")).upper()
    ep = rep.get("episode_index", "?")
    ms = rep.get("elapsed_ms", 0.0)
    headline = rep.get("headline_zh", "")
    return f"[{light}] ep#{ep} ({ms} ms) {headline}"


def _run_headless(args: argparse.Namespace) -> int:
    ctrl = CompanionWatchController(
        args.watch_dir,
        state_dir=args.state_dir,
        stable_ms=0.0 if args.once else float(args.stable_ms),
    )
    if args.once:
        reports = ctrl.poll_once()
        payload = {
            "watch_dir": str(ctrl.watch_dir),
            "detected_format": ctrl.snapshot()["detected_format"],
            "evaluated": len(reports),
            "reports": [r.to_dict() for r in reports],
            "coverage": ctrl.snapshot()["coverage"],
        }
        if args.json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            for rep in payload["reports"]:
                print(_format_cli_report(rep))
            print(f"Watched {len(reports)} episode(s) read-only in {ctrl.watch_dir}")
        return 0

    print(f"RoboCollect Watch (read-only) monitoring {ctrl.watch_dir} — Ctrl+C to stop")
    try:
        while True:
            for rep in ctrl.poll_once():
                print(_format_cli_report(rep.to_dict()), flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        return 0


def run_watch_command(args: argparse.Namespace) -> int:
    """Entrypoint for `robocollect watch <dir>` (headless CLI or local web dashboard)."""
    if args.headless or args.once:
        return _run_headless(args)
    if importlib.util.find_spec("fastapi") is None or importlib.util.find_spec("uvicorn") is None:
        print(
            "Web extra missing; pass --headless or install 'robocollect-station[web]'",
            file=sys.stderr,
        )
        return 2
    import uvicorn

    from .web.app import create_app

    host = str(args.host)
    port = int(args.port)
    for offset in range(20):
        candidate = port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex((host, candidate)) != 0:
                port = candidate
                break

    app = create_app(
        ui_mode="watch",
        watch_dir=args.watch_dir,
        watch_state_dir=args.state_dir,
    )
    url = f"http://{host}:{port}"
    print(f"RoboCollect Watch v{APP_VERSION} (read-only) -> {url} watching {args.watch_dir}")
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0
