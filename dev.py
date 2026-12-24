#!/usr/bin/env python3
"""Command-line entry point for ASH's background developer."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from automation.approval import apply_approved_proposal
from automation.background_dev import (
    desired_status_report as job_divergences,
    get_job,
    list_jobs,
    list_workers,
    recover_orphaned_job,
    run_development,
    start_development,
)
from automation.llm_providers import available_providers, provider_status
from automation.task_manager import (
    desired_status_report as task_divergences,
    list_tasks,
)
from core import __version__


def _print_job(job):
    print(f"Job:        {job.get('id')}")
    print(f"Task:       {job.get('title')}")
    print(f"Status:     {job.get('status')}")
    if job.get("error"):
        print(f"Error:      {job.get('error')}")
    for step in job.get("steps", []):
        line = f"  [{step.get('index')}] {step.get('title')} -> {step.get('status')}"
        if step.get("proposal"):
            line += f" ({step.get('proposal')})"
        if step.get("test") and not step["test"].get("passed"):
            line += f"  TEST: {step['test'].get('error')}"
        print(line)


def _run_demo():
    """Run a scripted, fully offline demo against temporary state files."""
    import automation.background_dev as background
    import automation.task_manager as tasks
    import core.assistant as assistant
    import core.memory as memory

    print("=" * 64)
    print("ASH CAPABILITY DEMO — offline, isolated, no real state touched")
    print("=" * 64)

    print("\n[1/5] Provider router")
    print("Available:", ", ".join(available_providers()) or "(none)")
    print(json.dumps(provider_status(), indent=2, default=str))

    with tempfile.TemporaryDirectory(prefix="ash_demo_") as directory:
        root = Path(directory)
        task_file = root / "tasks.json"
        job_file = root / "jobs.json"
        old_profile = memory.PROFILE_FILE
        memory.PROFILE_FILE = root / "profile.json"
        try:
            print("\n[2/5] Task lifecycle and desired-vs-actual state")
            task = tasks.add_task("Polish the README", "demo", path=task_file)
            tasks.claim_task(task["id"], path=task_file)
            tasks.heartbeat_task(task["id"], path=task_file)
            tasks.update_task(task["id"], "awaiting_approval", path=task_file)
            print(json.dumps({
                "task": tasks.load_tasks(path=task_file)[0],
                "divergences": tasks.desired_status_report(path=task_file),
            }, indent=2, default=str))

            print("\n[3/5] Memory admission and promotion")
            memory.set_memory_enabled(True)
            user_item = memory.add_memory("likes concise demos", "preference")
            internal = memory.add_memory(
                "derived: user likes demos", "fact",
                source="internal", scope="project",
            )
            print("user promoted:", user_item["promoted"])
            print("internal promoted:", internal["promoted"])
            print("before promotion, injected:", "derived:" in assistant.build_personal_memory_context())
            memory.promote_memory(internal["id"])
            print("after promotion, injected:", "derived:" in assistant.build_personal_memory_context())

            print("\n[4/5] Owner verification and orphan recovery")
            linked = tasks.add_task("Demo orphan", "", path=task_file)
            owner = background._make_owner()
            owner["pid"] = 99999999
            owner["proc_start"] = "1"
            job = {
                "id": "demo-orphan",
                "title": "demo",
                "status": "running",
                "task_id": linked["id"],
                "owner": owner,
                "started_at": "2000-01-01T00:00:00+00:00",
                "updated_at": "2000-01-01T00:00:00+00:00",
            }
            background._save_jobs({"demo-orphan": job}, job_file=job_file)
            tasks.update_task(
                linked["id"], "in_progress", path=task_file,
                active_job_id="demo-orphan", active_owner_nonce=owner["nonce"],
            )
            print("owner classification:", background._classify_job_owner("demo-orphan", job))
            print(json.dumps(
                background.recover_orphaned_job(
                    "demo-orphan", job_file=job_file, task_path=task_file
                ),
                indent=2, default=str,
            ))

            print("\n[5/5] Structured state")
            print(json.dumps({
                "tasks": tasks.list_tasks(path=task_file),
                "jobs": background._load_jobs(job_file),
                "divergences": {
                    "tasks": tasks.desired_status_report(path=task_file),
                    "jobs": background.desired_status_report(job_file=job_file),
                },
            }, indent=2, default=str))
        finally:
            memory.PROFILE_FILE = old_profile
    print("\nDemo complete. No repository state was modified.")


def main():
    parser = argparse.ArgumentParser(description="ASH background developer")
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="Develop a task")
    run_parser.add_argument("task", help="Task title")
    run_parser.add_argument("--description", default="", help="Task description")
    run_parser.add_argument("--auto-approve", action="store_true",
                           help="Auto-approve proposals that pass syntax checks")
    run_parser.add_argument("--steps", type=int, default=6,
                           help="Maximum number of steps")
    run_parser.add_argument("--provider", default=None,
                           help="Force a specific provider")
    run_parser.add_argument("--background", action="store_true",
                           help="Run in a background thread and return a job id")

    status_parser = subparsers.add_parser("status", help="Show job status")
    status_parser.add_argument("job_id", nargs="?", default=None)

    subparsers.add_parser("jobs", help="List all jobs")
    subparsers.add_parser("providers", help="Show provider availability")
    subparsers.add_parser(
        "demo", help="Run a scripted offline capability demo"
    )

    ui_parser = subparsers.add_parser(
        "ui", help="Start the local Liquid Glass web interface"
    )
    ui_parser.add_argument(
        "--host", default="127.0.0.1", help="Bind address (loopback by default)"
    )
    ui_parser.add_argument("--port", type=int, default=8765, help="Port (default 8765)")

    state_parser = subparsers.add_parser(
        "state", help="Show structured ASH state"
    )
    state_parser.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
    )

    lint_parser = subparsers.add_parser(
        "lint", help="Run ruff static analysis on the ASH source tree"
    )
    lint_parser.add_argument(
        "--fix", action="store_true",
        help="Auto-fix lint violations where safe to do so",
    )
    lint_parser.add_argument(
        "--format-check", action="store_true",
        help="Also run ruff format --check (no changes)",
    )
    lint_parser.add_argument(
        "paths", nargs="*", default=["."],
        help="Files or directories to lint (default: whole tree)",
    )

    apply_parser = subparsers.add_parser(
        "apply", help="Apply an approved proposal to its project target"
    )
    apply_parser.add_argument("proposal", help="Proposal path under automation/proposals/")

    recover_parser = subparsers.add_parser(
        "recover",
        help="Recover an orphaned job and reconcile its linked task",
    )
    recover_parser.add_argument("job_id", help="Job id to recover")
    recover_parser.add_argument(
        "--allow-unknown-owner",
        action="store_true",
        help="Explicitly allow recovery when ownership cannot be proven dead",
    )
    recover_parser.add_argument(
        "--reason", default=None, help="Reason recorded in the recovery result",
    )

    orchestrate_parser = subparsers.add_parser(
        "orchestrate",
        help="Plan a task with multiple agents and queue proposals for approval",
    )
    orchestrate_parser.add_argument("task", help="Task title")
    orchestrate_parser.add_argument("--description", default="", help="Task description")
    orchestrate_parser.add_argument("--steps", type=int, default=3,
                                   help="Maximum number of planned steps")
    orchestrate_parser.add_argument("--workers", type=int, default=None,
                                   help="Parallel drafting workers (1-3, default 1)")
    orchestrate_parser.add_argument("--review", action="store_true",
                                   help="Ask the reviewer agent to gate each proposal")
    orchestrate_parser.add_argument("--provider", default=None,
                                   help="Force a specific provider")

    payments_parser = subparsers.add_parser(
        "payments", help="Show payment configuration state and ledger totals"
    )
    payments_parser.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
    )

    args = parser.parse_args()

    if args.command == "run":
        if args.background:
            job_id = start_development(
                args.task, args.description,
                auto_approve=args.auto_approve,
                max_steps=args.steps,
                provider=args.provider,
            )
            print(f"Started background job: {job_id}")
            return
        job = run_development(
            args.task, args.description,
            auto_approve=args.auto_approve,
            max_steps=args.steps,
            provider=args.provider,
        )
        _print_job(job)
        return

    if args.command == "status":
        if args.job_id:
            job = get_job(args.job_id)
            if job is None:
                print(f"Unknown job: {args.job_id}")
                return
            _print_job(job)
        else:
            for job in list_jobs().values():
                print(f"{job.get('id')}  {job.get('status')}  {job.get('title')}")
        return

    if args.command == "jobs":
        for job in list_jobs().values():
            print(f"{job.get('id')}  {job.get('status')}  {job.get('title')}")
        return

    if args.command == "providers":
        print("Available:", ", ".join(available_providers()) or "(none)")
        print(json.dumps(provider_status(), indent=2))
        return

    if args.command == "demo":
        _run_demo()
        return

    if args.command == "ui":
        from ash_ui.server import create_server
        server = create_server(args.host, args.port)
        print(f"ASH {__version__} Liquid Glass → http://{args.host}:{server.server_port}")
        print("Press Ctrl+C to stop. Bound to loopback only.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return

    if args.command == "state":
        data = {
            "jobs": list_jobs(),
            "tasks": list_tasks(),
            "workers": list_workers(),
            "providers": provider_status(),
            "available_providers": available_providers(),
            "divergences": {
                "tasks": task_divergences(),
                "jobs": job_divergences(),
            },
        }
        if args.json:
            print(json.dumps(data, indent=2, default=str))
        else:
            print(f"Jobs: {len(data['jobs'])}  Tasks: {len(data['tasks'])}  Workers: {len(data['workers'])}")
            print("Available providers:", ", ".join(data["available_providers"]) or "(none)")
        return

    if args.command == "lint":
        import shutil
        import subprocess

        ruff = shutil.which("ruff")
        if ruff is None:
            print("ruff not found on PATH; install ruff to use `dev.py lint`")
            return 1
        cmd = [ruff, "check"]
        if args.fix:
            cmd.append("--fix")
        cmd.extend(args.paths)
        print(f"Running: {' '.join(cmd)}")
        result = subprocess.run(cmd)
        if result.returncode != 0:
            print(f"ruff check failed (exit {result.returncode})")
            return result.returncode
        if args.format_check:
            fmt = [ruff, "format", "--check"] + list(args.paths)
            print(f"Running: {' '.join(fmt)}")
            result = subprocess.run(fmt)
            if result.returncode != 0:
                print(f"ruff format --check failed (exit {result.returncode})")
                return result.returncode
        print("ruff: no issues found")
        return 0

    if args.command == "apply":
        result = apply_approved_proposal(args.proposal)
        print(json.dumps(result, indent=2))
        return

    if args.command == "recover":
        result = recover_orphaned_job(
            args.job_id,
            allow_unknown_owner=args.allow_unknown_owner,
            reason=args.reason,
        )
        print(json.dumps(result, indent=2))
        return

    if args.command == "orchestrate":
        from automation.orchestrator import run_orchestration
        report = run_orchestration(
            args.task,
            args.description,
            max_steps=args.steps,
            workers=args.workers,
            review=args.review,
            provider=args.provider,
        )
        print(json.dumps(report, indent=2))
        return

    if args.command == "payments":
        from payments.gateway import payment_config
        from payments.ledger import totals
        data = {"config": payment_config(), "totals": totals()}
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            config = data["config"]
            print(f"Provider: {config['provider']}  Currency: {config['currency']}  Live: {config['live']}")
            print(f"Stripe key: {config['stripe_key_set']}  webhook: {config['stripe_webhook_set']}")
            print(f"Razorpay key: {config['razorpay_key_set']}  webhook: {config['razorpay_webhook_set']}")
            print(f"Paid events: {data['totals']['paid_events']}  Amount (minor): {data['totals']['amount_minor']}")
        return

    parser.print_help()


if __name__ == "__main__":
    main()
