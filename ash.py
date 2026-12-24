#!/usr/bin/env python3
"""Friendly command line for ASH (Autonomous Smart Helper)."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import __version__
from core.assistant import handle_memory_command, main as chat_main
import dev


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="ash", description="ASH — Autonomous Smart Helper"
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("chat", help="Start the conversational assistant")
    sub.add_parser("demo", help="Run the offline capability demo")
    sub.add_parser("status", help="Show provider and state summary")
    ui = sub.add_parser("ui", help="Start the local Liquid Glass web interface")
    ui.add_argument("--host", default="127.0.0.1", help="Bind address (loopback by default)")
    ui.add_argument("--port", type=int, default=8765, help="Port (default 8765)")
    ui.add_argument("--daemon", action="store_true", help="Start detached and return")
    ui.add_argument("--stop", action="store_true", help="Stop the detached ASH server")
    ui.add_argument("--status", action="store_true", help="Check the detached ASH server")
    ui.add_argument("--daemon-child", action="store_true", help=argparse.SUPPRESS)
    ui.add_argument("--instance-id", default=None, help=argparse.SUPPRESS)

    memory = sub.add_parser("memory", help="Run a memory command")
    memory.add_argument(
        "args",
        nargs=argparse.REMAINDER,
        help='e.g. on, list, add category "content", update ID "content"',
    )

    sub.add_parser("version", help="Print the ASH version")

    args = parser.parse_args(argv)

    if args.command == "chat":
        chat_main()
        return 0

    if args.command == "demo":
        dev._run_demo()
        return 0

    if args.command == "status":
        print(f"ASH {__version__}")
        print("Providers:", ", ".join(dev.available_providers()) or "(none)")
        print(json.dumps({
            "jobs": len(dev.list_jobs()),
            "tasks": len(dev.list_tasks()),
            "workers": len(dev.list_workers()),
            "divergences": {
                "tasks": dev.task_divergences(),
                "jobs": dev.job_divergences(),
            },
        }, indent=2, default=str))
        return 0

    if args.command == "memory":
        command = " ".join(["/memory"] + list(args.args)) if args.args else "/memory"
        print(handle_memory_command(command))
        return 0

    if args.command == "ui":
        from ash_ui.daemon import (
            DaemonError,
            daemon_status,
            serve_daemon_child,
            start_daemon,
            stop_daemon,
        )
        modes = (args.daemon, args.stop, args.status, args.daemon_child)
        if sum(bool(mode) for mode in modes) > 1:
            parser.error("choose only one daemon lifecycle mode")
        if args.daemon_child:
            if not args.instance_id:
                parser.error("daemon child requires an instance id")
            try:
                serve_daemon_child(args.host, args.port, args.instance_id,
                                   ROOT / "ash.py")
            except DaemonError as error:
                print(f"ASH daemon startup failed: {error}", file=sys.stderr)
                return 2
            return 0
        if args.instance_id:
            parser.error("--instance-id is reserved for the daemon child")
        if args.daemon or args.stop or args.status:
            if args.port == 0:
                parser.error("daemon lifecycle modes require a fixed non-zero port")
            try:
                if args.daemon:
                    result = start_daemon(args.host, args.port, ROOT / "ash.py")
                elif args.stop:
                    result = stop_daemon(args.host, args.port)
                else:
                    result = daemon_status(args.host, args.port)
            except DaemonError as error:
                result = {"status": "unknown", "error": str(error)}
            print(json.dumps(result, sort_keys=True))
            return 0 if result.get("status") in {
                "running", "stopping", "starting", "child-starting", "stopped"
            } else 2

        from ash_ui.server import create_server
        try:
            server = create_server(args.host, args.port)
        except OSError as error:
            reason = getattr(error, "strerror", None) or str(error)
            print(f"ASH UI could not start on {args.host}:{args.port}: {reason}",
                  file=sys.stderr)
            print("Another ASH instance may be using the port. Stop it with "
                  "`ash ui --stop`, or choose another --port.", file=sys.stderr)
            return 2
        except ValueError as error:
            print(f"ASH UI could not start: {error}", file=sys.stderr)
            return 2
        print(f"ASH {__version__} Liquid Glass → http://{args.host}:{server.server_port}", flush=True)
        print("Press Ctrl+C to stop. Bound to loopback only.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0

    if args.command == "version":
        print(__version__)
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
