"""CLI entrypoint for RoboCollect Station (zero-web core CLI and CI verification gates)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from .adapters.registry import list_adapters, sim_extra_installed
from .bench import format_benchmark_summary, run_steady_state_benchmark
from .cli_export import run_export_command
from .cli_watch import run_watch_command
from .engine.session import EdgeSessionController
from .faults.verify import verify_chaos_suite
from .sinks.registry import list_sinks
from .verify import verify_dataset
from .version import APP_VERSION, DEFAULT_PORT


def resolve_robodata_cli() -> str | None:
    """Locate robodata CLI via explicit ROBOCOLLECT_ROBODATA_BIN env var or system PATH."""
    override = os.environ.get("ROBOCOLLECT_ROBODATA_BIN", "").strip()
    if override and Path(override).is_file():
        return str(Path(override))
    return shutil.which("robodata")


def _cmd_doctor(args: argparse.Namespace) -> int:
    adapters = [a.to_dict() for a in list_adapters()]
    robodata_cli = resolve_robodata_cli()
    info = {
        "app_version": APP_VERSION,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "web_extra_installed": importlib.util.find_spec("fastapi") is not None,
        "camera_extra_installed": importlib.util.find_spec("cv2") is not None,
        "sim_extra_installed": sim_extra_installed(),
        "mcp_extra_installed": importlib.util.find_spec("mcp") is not None,
        "robodata_cli_path": robodata_cli or "",
        "adapters": adapters,
        "sinks": list_sinks(),
    }
    if args.json:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        print(f"RoboCollect Station v{APP_VERSION} (Python {info['python']} on {info['platform']})")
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
        print(f"Summary: {report['passed_count']}/{report['total_count']} ({report['elapsed_s']}s)")
    return 0 if report["passed"] else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    report = verify_dataset(args.dataset_dir, decode_videos=not args.fast)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        for item in [*report.issues, *report.warnings]:
            ep = "-" if item.episode_index is None else item.episode_index
            print(f"[{item.code}] episode={ep}: {item.detail}")
        status = "OK" if report.ok else "FAIL"
        print(f"{status}: {report.episodes_checked} episode(s), {len(report.issues)} issue(s)")
    return 0 if report.ok else 1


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
    opts = {"env_id": args.env_id} if args.env_id else None
    ctrl = EdgeSessionController(
        output_dir=args.output_dir,
        adapter_id=args.adapter,
        sink_id=args.sink,
        fps=int(args.fps),
        width=int(args.width),
        height=int(args.height),
        task_prompt=args.task,
        adapter_options=opts,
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
    exe = resolve_robodata_cli()
    if not exe:
        print("robodata CLI not found. Install: pip install robodata-workbench", file=sys.stderr)
        return 2
    cmd = [exe, "check", "--data-root", str(args.data_root), "--fail-on-incomplete"]
    return int(subprocess.run(cmd, check=False).returncode)


def _cmd_mcp(args: argparse.Namespace) -> int:
    if importlib.util.find_spec("mcp") is None:
        print("Install mcp extra: pip install 'robocollect-station[mcp]'", file=sys.stderr)
        return 2
    from .mcp_server import run_mcp_server

    return run_mcp_server(
        output_dir=args.output_dir,
        adapter_id=args.adapter,
        env_id=args.env_id,
        sink_id=args.sink,
        fps=int(args.fps),
        width=int(args.width),
        height=int(args.height),
        attach_url=args.attach,
    )


def _cmd_serve(args: argparse.Namespace) -> int:
    if importlib.util.find_spec("fastapi") is None or importlib.util.find_spec("uvicorn") is None:
        print("Install web extra: pip install 'robocollect-station[web]'", file=sys.stderr)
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

    mode = "demo" if args.demo else "station"
    app = create_app(
        output_dir=args.output_dir, adapter_id=args.adapter, fps=int(args.fps), ui_mode=mode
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

    p_doc = sub.add_parser("doctor", help="Check Python environment, extras, adapters, and sinks")
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(handler=_cmd_doctor)

    p_chaos = sub.add_parser("verify-chaos", help="Run all 6 deterministic chaos scenarios")
    p_chaos.add_argument("--work-root", type=Path, default=None)
    p_chaos.add_argument("--json", action="store_true")
    p_chaos.set_defaults(handler=_cmd_verify_chaos)

    p_ver = sub.add_parser("verify", help="Check a LeRobot v2.1 dataset against invariants")
    p_ver.add_argument("dataset_dir", type=Path)
    p_ver.add_argument("--json", action="store_true")
    p_ver.add_argument("--fast", action="store_true", help="Count video frames from metadata")
    p_ver.set_defaults(handler=_cmd_verify)

    p_bench = sub.add_parser("bench", help="Run sustained edge steady-state benchmark")
    p_bench.add_argument("--duration", type=float, default=10.0)
    p_bench.add_argument("--fps", type=int, default=30)
    p_bench.add_argument("--width", type=int, default=640)
    p_bench.add_argument("--height", type=int, default=480)
    p_bench.add_argument("--output-dir", type=Path, default=None)
    p_bench.add_argument("--quick", action="store_true")
    p_bench.set_defaults(handler=_cmd_bench)

    p_rec = sub.add_parser("record", help="Headless CLI recording directly to DatasetSink")
    p_rec.add_argument("--output-dir", type=Path, default=Path("./robocollect_session"))
    p_rec.add_argument("--adapter", default="synthetic")
    p_rec.add_argument("--env-id", default=None)
    p_rec.add_argument("--sink", default="lerobot_v21")
    p_rec.add_argument("--fps", type=int, default=30)
    p_rec.add_argument("--width", type=int, default=640)
    p_rec.add_argument("--height", type=int, default=480)
    p_rec.add_argument("--duration", type=float, default=5.0)
    p_rec.add_argument("--task", default="cli_demo_task")
    p_rec.set_defaults(handler=_cmd_record)

    p_chk = sub.add_parser("check-robodata", help="Verify recorded dataset via RoboData CLI")
    p_chk.add_argument("data_root", type=Path)
    p_chk.set_defaults(handler=_cmd_check_robodata)

    p_srv = sub.add_parser("serve", help="Launch local RoboCollect Edge Cockpit web UI")
    p_srv.add_argument(
        "--output-dir", type=Path, default=Path.home() / ".cache" / "robocollect" / "session"
    )
    p_srv.add_argument("--adapter", default="synthetic")
    p_srv.add_argument("--fps", type=int, default=30)
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_srv.add_argument("--no-browser", action="store_true")
    p_srv.add_argument("--demo", action="store_true", help="Launch legacy 3D sandbox demo cockpit")
    p_srv.set_defaults(handler=_cmd_serve)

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

    p_exp = sub.add_parser("export", help="Validate and export LeRobotDataset v3.0")
    p_exp.add_argument("dataset_dir", type=Path)
    p_exp.add_argument("-o", "--output-dir", type=Path, required=True)
    p_exp.add_argument("--v3", action="store_true", help="Export standard LeRobotDataset v3.0")
    p_exp.add_argument("--exclude-red", action="store_true", help="Skip QC red-light episodes")
    p_exp.add_argument("--exclude-filled", action="store_true", help="Skip frame-filled episodes")
    p_exp.add_argument("--overwrite", action="store_true")
    p_exp.add_argument("--json", action="store_true")
    p_exp.set_defaults(handler=run_export_command)

    p_mcp = sub.add_parser("mcp", help="Run RoboCollect Station MCP server over stdio")
    p_mcp.add_argument(
        "--output-dir", type=Path, default=Path.home() / ".cache" / "robocollect" / "mcp_session"
    )
    p_mcp.add_argument("--adapter", default="synthetic")
    p_mcp.add_argument("--env-id", default=None)
    p_mcp.add_argument("--sink", default="lerobot_v21")
    p_mcp.add_argument("--fps", type=int, default=30)
    p_mcp.add_argument("--width", type=int, default=320)
    p_mcp.add_argument("--height", type=int, default=240)
    p_mcp.add_argument(
        "--attach",
        default=None,
        help="Optional loopback URL of a running `robocollect serve` (e.g. http://127.0.0.1:8764)",
    )
    p_mcp.set_defaults(handler=_cmd_mcp)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
