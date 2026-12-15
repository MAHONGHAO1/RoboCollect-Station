"""CLI entrypoint for RoboCollect Station (works zero-web for core CLI & CI gates)."""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Sequence

from .adapters.registry import list_adapters
from .bench import format_benchmark_summary, run_steady_state_benchmark
from .chaos import verify_chaos_suite
from .engine.capture_loop import EdgeSessionController
from .version import APP_VERSION, DEFAULT_PORT


def _cmd_doctor(args: argparse.Namespace) -> int:
    adapters = [a.to_dict() for a in list_adapters()]
    robodata_cli = shutil.which("robodata")
    info = {
        "app_version": APP_VERSION,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "web_extra_installed": importlib.util.find_spec("fastapi") is not None,
        "camera_extra_installed": importlib.util.find_spec("cv2") is not None,
        "sim_extra_installed": (
            importlib.util.find_spec("gymnasium") is not None
            and importlib.util.find_spec("mujoco") is not None
        ),
        "robodata_cli_path": robodata_cli or "",
        "adapters": adapters,
    }
    if args.json:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        print(f"RoboCollect Station v{APP_VERSION} (Python {info['python']} on {info['platform']})")
        print(
            f"Extras: web={info['web_extra_installed']} "
            f"camera={info['camera_extra_installed']} sim={info['sim_extra_installed']}"
        )
        print(f"RoboData CLI: {robodata_cli or 'not found in PATH'}")
        for item in adapters:
            status = "ready" if item["available"] else f"unavailable ({item['unavailable_reason']})"
            print(f"  - {item['adapter_id']}: {status}")
    return 0


def _cmd_verify_chaos(args: argparse.Namespace) -> int:
    report = verify_chaos_suite(work_root=args.work_root)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        for item in report["scenarios"]:
            mark = "PASS" if item["passed"] else "FAIL"
            print(f"[{mark}] {item['id']} {item['name']} -> {item}")
        print(
            f"Summary: {report['passed_count']}/{report['total_count']} passed "
            f"in {report['elapsed_s']}s"
        )
    return 0 if report["passed"] else 1


def _cmd_bench(args: argparse.Namespace) -> int:
    duration = 3.0 if args.quick else float(args.duration)
    width, height = (320, 240) if args.quick else (args.width, args.height)
    report = run_steady_state_benchmark(
        duration_s=duration,
        fps=int(args.fps),
        width=width,
        height=height,
        output_dir=args.output_dir,
    )
    print(format_benchmark_summary(report))
    return 0 if report["passed"] else 1


def _cmd_record(args: argparse.Namespace) -> int:
    ctrl = EdgeSessionController(
        output_dir=args.output_dir,
        adapter_id=args.adapter,
        fps=int(args.fps),
        width=int(args.width),
        height=int(args.height),
        task_prompt=args.task,
    )
    try:
        preflight = ctrl.run_preflight()
        if not preflight.passed:
            print(json.dumps(preflight.to_dict(), indent=2, ensure_ascii=False), file=sys.stderr)
            return 2
        ctrl.start_recording(task_prompt=args.task)
        time.sleep(max(0.5, float(args.duration)))
        res = ctrl.stop_recording()
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    finally:
        ctrl.shutdown()


def _cmd_check_robodata(args: argparse.Namespace) -> int:
    exe = shutil.which("robodata")
    if not exe:
        print(
            "robodata CLI not found in PATH. Install with: pip install robodata-workbench",
            file=sys.stderr,
        )
        return 2
    cmd = [exe, "check", "--data-root", str(args.data_root), "--fail-on-incomplete"]
    completed = subprocess.run(cmd, check=False)
    return int(completed.returncode)


def _cmd_serve(args: argparse.Namespace) -> int:
    if importlib.util.find_spec("fastapi") is None or importlib.util.find_spec("uvicorn") is None:
        print(
            "Web UI requires optional [web] extra. Install: pip install 'robocollect-station[web]'",
            file=sys.stderr,
        )
        return 2
    import socket
    import webbrowser

    import uvicorn

    from .web.app import create_app

    host = args.host
    port = int(args.port)
    for offset in range(20):
        candidate = port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex((host, candidate)) != 0:
                port = candidate
                break

    app = create_app(
        output_dir=args.output_dir,
        adapter_id=args.adapter,
        fps=int(args.fps),
    )
    url = f"http://{host}:{port}"
    print(f"RoboCollect Station v{APP_VERSION} running at {url}")
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="robocollect",
        description="RoboCollect Station: edge-reliable LeRobot v2.1 data collector",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {APP_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check Python environment, extras, and adapters")
    p_doc.add_argument("--json", action="store_true", help="Emit JSON output")
    p_doc.set_defaults(handler=_cmd_doctor)

    p_chaos = sub.add_parser("verify-chaos", help="Run all 6 deterministic chaos fault-injection tests")
    p_chaos.add_argument("--work-root", type=Path, default=None)
    p_chaos.add_argument("--json", action="store_true")
    p_chaos.set_defaults(handler=_cmd_verify_chaos)

    p_bench = sub.add_parser("bench", help="Run sustained edge steady-state benchmark")
    p_bench.add_argument("--duration", type=float, default=10.0)
    p_bench.add_argument("--fps", type=int, default=30)
    p_bench.add_argument("--width", type=int, default=640)
    p_bench.add_argument("--height", type=int, default=480)
    p_bench.add_argument("--output-dir", type=Path, default=None)
    p_bench.add_argument("--quick", action="store_true", help="Short 3s CI smoke benchmark")
    p_bench.set_defaults(handler=_cmd_bench)

    p_rec = sub.add_parser("record", help="Headless CLI recording directly to LeRobot v2.1")
    p_rec.add_argument("--output-dir", type=Path, default=Path("./robocollect_session"))
    p_rec.add_argument("--adapter", default="synthetic")
    p_rec.add_argument("--fps", type=int, default=30)
    p_rec.add_argument("--width", type=int, default=640)
    p_rec.add_argument("--height", type=int, default=480)
    p_rec.add_argument("--duration", type=float, default=5.0)
    p_rec.add_argument("--task", default="cli_demo_task")
    p_rec.set_defaults(handler=_cmd_record)

    p_chk = sub.add_parser("check-robodata", help="Verify a recorded directory via RoboData CLI")
    p_chk.add_argument("data_root", type=Path)
    p_chk.set_defaults(handler=_cmd_check_robodata)

    p_srv = sub.add_parser("serve", help="Launch local RoboCollect Edge Cockpit web UI")
    p_srv.add_argument("--output-dir", type=Path, default=Path.home() / ".cache" / "robocollect" / "session")
    p_srv.add_argument("--adapter", default="synthetic")
    p_srv.add_argument("--fps", type=int, default=30)
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_srv.add_argument("--no-browser", action="store_true")
    p_srv.set_defaults(handler=_cmd_serve)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
