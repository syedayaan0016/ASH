#!/usr/bin/env python3
"""Command-line entry point for ASH's background developer."""

import argparse
import json
import os
import sys
import time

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

    state_parser = subparsers.add_parser(
        "state", help="Show structured ASH state"
    )
    state_parser.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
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

    parser.print_help()


if __name__ == "__main__":
    main()
