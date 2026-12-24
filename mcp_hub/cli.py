"""Command line for the ASH MCP hub.

    python -m mcp_hub.cli status
    python -m mcp_hub.cli discover [server ...]
    python -m mcp_hub.cli tools [query]
    python -m mcp_hub.cli plan "make a 40 second mystery short"
    python -m mcp_hub.cli run "make a 40 second mystery short"
    python -m mcp_hub.cli resume TASK_ID --approve STEP_ID
    python -m mcp_hub.cli cancel TASK_ID
    python -m mcp_hub.cli history

Nothing is published, paid for or deleted without an explicit --approve for
that step. Add --json for machine-readable output.
"""
from __future__ import annotations

import argparse
import json
import sys

from mcp_hub.service import MCPHubService


def _print(value, as_json: bool) -> None:
    if as_json:
        print(json.dumps(value, indent=2, ensure_ascii=False))
        return
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                print("  ".join(f"{key}={val}" for key, val in item.items()
                                if key not in {"description"}))
            else:
                print(item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                print(f"{key}:")
                print(json.dumps(item, indent=2, ensure_ascii=False)[:4000])
            else:
                print(f"{key}: {item}")
        return
    print(value)


def _approvals(args, task_id: str) -> dict:
    return {f"{task_id}:{step}": True for step in getattr(args, "approve", []) or []}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mcp_hub", description="ASH MCP hub")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine-readable output")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status", parents=[common], help="servers, capabilities, studios, recent tasks")

    discover = sub.add_parser("discover", parents=[common], help="connect and list tools")
    discover.add_argument("servers", nargs="*")

    tools = sub.add_parser("tools", parents=[common], help="list discovered tools")
    tools.add_argument("query", nargs="?", default="")

    plan = sub.add_parser("plan", parents=[common], help="turn a request into a plan without running it")
    plan.add_argument("request")

    run = sub.add_parser("run", parents=[common], help="plan and execute a request")
    run.add_argument("request")
    run.add_argument("--approve", action="append", default=[], metavar="STEP_ID")

    resume = sub.add_parser("resume", parents=[common], help="continue a task that waited for approval")
    resume.add_argument("task_id")
    resume.add_argument("--approve", action="append", default=[], metavar="STEP_ID")

    call = sub.add_parser("call", parents=[common], help="call one tool directly")
    call.add_argument("server")
    call.add_argument("tool")
    call.add_argument("--args", default="{}", help="JSON object of arguments")
    call.add_argument("--approve", action="append", default=[], metavar="STEP_ID")

    cancel = sub.add_parser("cancel", parents=[common], help="request cancellation of a task")
    cancel.add_argument("task_id")

    history = sub.add_parser("history", parents=[common], help="recent task history")
    history.add_argument("--limit", type=int, default=20)

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    service = MCPHubService()

    if args.command == "status":
        _print(service.status(), args.json)
        return 0
    if args.command == "discover":
        report = service.refresh(args.servers or None)
        _print(report, args.json)
        return 0
    if args.command == "tools":
        _print(service.tools(args.query), args.json)
        return 0
    if args.command == "plan":
        plan = service.plan(args.request)
        _print(plan, args.json)
        return 0
    if args.command == "run":
        plan = service.plan(args.request)
        if not args.json:
            print(f"Plan {plan['id']} ({len(plan['steps'])} steps, studio {plan['studio'] or 'auto'})")
            for step in plan["steps"]:
                print(f"  {step['id']}: {step['description'] or step['capability']}")
            for note in plan["notes"]:
                print(f"note: {note}")
        # The task id is generated during the run; a first pass with no
        # approvals discovers which steps need one.
        outcome = service.run(plan)
        if outcome["state"] == "waiting_approval" and args.approve:
            approvals = _approvals(args, outcome["task_id"])
            outcome = service.resume(outcome["task_id"], approvals)
        _print(outcome, args.json)
        return 2 if outcome["state"] == "waiting_approval" else (
            0 if outcome["state"] in {"completed", "partial"} else 1
        )
    if args.command == "resume":
        outcome = service.resume(args.task_id, _approvals(args, args.task_id))
        _print(outcome, args.json)
        return 2 if outcome["state"] == "waiting_approval" else (
            0 if outcome["state"] in {"completed", "partial"} else 1
        )
    if args.command == "call":
        try:
            arguments = json.loads(args.args)
        except json.JSONDecodeError:
            print("--args must be a JSON object", file=sys.stderr)
            return 1
        outcome = service.call_tool(args.server, args.tool, arguments)
        if outcome["state"] == "waiting_approval" and args.approve:
            outcome = service.resume(outcome["task_id"], _approvals(args, outcome["task_id"]))
        _print(outcome, args.json)
        return 2 if outcome["state"] == "waiting_approval" else (
            0 if outcome["state"] in {"completed", "partial"} else 1
        )
    if args.command == "cancel":
        _print(service.cancel(args.task_id), args.json)
        return 0
    if args.command == "history":
        _print(service.history(args.limit), args.json)
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
