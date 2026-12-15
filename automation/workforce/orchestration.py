"""Workforce orchestration: classify, decompose, select, execute, recover.

Extends (does not replace) ``automation.orchestrator``: that module drafts
code proposals through the safe task/proposal path; this module coordinates
*which specialist* runs *which subtask*, in dependency order, with bounded
concurrency and recorded history.

Design constraints (TITAN directive):
- Deterministic classification first: no model call is spent on routing.
- Selection comes from the canonical registry (``registry.select``); manual
  agent assignment is supported and validated.
- Dependency-aware execution: independent subtasks run in parallel inside a
  level, levels run sequentially (Kahn topological order).
- Failed-agent recovery: a failed attempt retries with the next ranked
  specialist, bounded by ``retries``.
- Resumption: every run is persisted as JSON; ``resume_run`` re-runs only
  non-ok subtasks.
- Context isolation: each agent receives only the context keys inside its
  ``context_scope`` — never the whole shared context.
- The default executor routes through the existing hybrid provider layer
  (``providers.llm`` via the ``automation.llm_providers`` shim), so provider
  priorities, quotas, cooldowns and local fallback are preserved. Nothing
  here assumes extra API quota or free model access.
- No repository side effects: executors return text; writing files remains
  the caller's explicit, reviewed action.

All network-capable behaviour sits behind the injectable ``executor`` so
the test suite runs with zero model calls and zero idle processes.
"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .adapters import agent_prompt
from .registry import AgentRegistry, AgentSpec, RegistryError

logger = logging.getLogger("ash.workforce.orchestration")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_HISTORY_DIR = PROJECT_ROOT / "automation" / "state" / "workforce"

MAX_LEVEL_WORKERS = 3  # device-conscious bound, mirrors orchestrator.MAX_WORKERS
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")

# Keyword → capability tag. Only tags that exist in definitions.json are
# used, so classification always lands on a real specialist capability.
_KEYWORDS = (
    ("architecture", "architecture"), ("architect", "architecture"),
    ("system design", "system-design"), ("refactor", "architecture"),
    ("frontend", "ui-implementation"), ("front-end", "ui-implementation"),
    ("ui ", "ui-implementation"), ("css", "css"), ("javascript", "javascript"),
    ("backend", "api-design"), ("api", "api-design"), ("endpoint", "api-design"),
    ("database", "database"), ("sql", "database"), ("postgres", "database"),
    ("android", "android"), ("apk", "android"), ("gradle", "packaging"),
    ("test", "testing"), ("regression", "regression"), ("pytest", "pytest"),
    ("review", "review"), ("correctness", "correctness"),
    ("bug", "debugging"), ("crash", "debugging"), ("debug", "debugging"),
    ("traceback", "logs"), ("logs", "logs"), ("root cause", "root-cause"),
    ("security", "security"), ("vulnerab", "security"), ("threat", "threat-modeling"),
    ("secret", "secret-hygiene"), ("token", "secret-hygiene"),
    ("password", "secret-hygiene"), ("permission", "permissions"),
    ("chmod", "permissions"), ("document", "documentation"), ("readme", "documentation"),
    ("provider", "providers"), ("quota", "quota"), ("fallback", "fallback"),
    ("context", "context-isolation"), ("memory", "context-isolation"),
    ("prompt", "summarization"),
)


class PlanError(RegistryError):
    """Raised when a task plan is inconsistent or unsafe to run."""


def classify_task(text) -> tuple:
    """Deterministic capability classification. No model call."""
    if not isinstance(text, str) or not text.strip():
        raise PlanError("classification needs non-empty text")
    lowered = text.lower()
    caps = {cap for keyword, cap in _KEYWORDS if keyword in lowered}
    return tuple(sorted(caps)) or ("system-design",)


def decompose(title, description="", *, capabilities=None, max_subtasks=3):
    """Deterministic decomposition into design → implement → verify.

    Callers with their own plan pass it to ``build_plan`` instead.
    """
    if not isinstance(title, str) or not title.strip():
        raise PlanError("decompose needs a non-empty title")
    caps = tuple(capabilities) if capabilities else classify_task(f"{title} {description}")
    if not isinstance(description, str) or not description.strip():
        return [{"id": "task", "title": title, "capabilities": caps, "depends_on": []}]
    steps = [
        {"id": "design", "title": f"Design: {title}", "capabilities": caps, "depends_on": []},
        {"id": "implement", "title": f"Implement: {title}", "capabilities": caps,
         "depends_on": ["design"]},
        {"id": "verify", "title": f"Verify: {title}",
         "capabilities": ("testing", "regression"), "depends_on": ["implement"]},
    ]
    try:
        count = max(1, int(max_subtasks))
    except (TypeError, ValueError):
        raise PlanError("max_subtasks must be an integer") from None
    return steps[:min(count, len(steps))]


def topological_levels(subtasks):
    """Kahn's algorithm: returns levels (lists of ids) for dependency order."""
    remaining = {sub["id"]: set(sub.get("depends_on", [])) for sub in subtasks}
    done = set()
    levels = []
    while remaining:
        ready = sorted(sid for sid, deps in remaining.items() if deps <= done)
        if not ready:
            raise PlanError("dependency cycle in plan")
        levels.append(ready)
        for sid in ready:
            del remaining[sid]
        done.update(ready)
    return levels


def detect_conflicts(subtasks):
    """Plan-level conflict detection; raises PlanError with the first conflict."""
    if not isinstance(subtasks, (list, tuple)) or not subtasks:
        raise PlanError("plan needs at least one subtask")
    seen = set()
    outputs = {}
    for sub in subtasks:
        if not isinstance(sub, dict):
            raise PlanError("subtasks must be objects")
        sid = sub.get("id")
        if not isinstance(sid, str) or not sid:
            raise PlanError("every subtask needs an id")
        if sid in seen:
            raise PlanError(f"duplicate subtask id: {sid}")
        seen.add(sid)
        deps = sub.get("depends_on", [])
        if not isinstance(deps, (list, tuple)) or not all(isinstance(d, str) for d in deps):
            raise PlanError(f"{sid}: depends_on must be a list of ids")
        if sid in deps:
            raise PlanError(f"{sid}: subtask depends on itself")
        output = sub.get("output")
        if isinstance(output, str) and output.strip():
            if output in outputs:
                raise PlanError(
                    f"output conflict: {outputs[output]} and {sid} both target {output}")
            outputs[output] = sid
    for sub in subtasks:
        for dep in sub.get("depends_on", []):
            if dep not in seen:
                raise PlanError(f"{sub['id']}: unknown dependency {dep}")
    return topological_levels(subtasks)


def isolate_context(context, agent: AgentSpec) -> dict:
    """Context isolation: only keys inside the agent's declared scope."""
    if not context:
        return {}
    if not isinstance(context, dict):
        raise PlanError("context must be a dict")
    return {key: value for key, value in context.items() if agent.may_receive(key)}


def _rank_candidates(caps, registry, harness, used):
    ranked = registry.select(list(caps), harness=harness, limit=None)
    if not ranked:
        raise PlanError(f"no specialist covers {sorted(caps)}")
    fresh = [s.id for s in ranked if s.id not in used]
    stale = [s.id for s in ranked if s.id in used]
    return fresh + stale


def build_plan(title, description="", *, subtasks=None, registry=None,
               agents=None, harness="ash"):
    """Build an executable plan: validate, assign specialists, order levels.

    ``agents`` optionally maps subtask id → agent id for manual selection;
    auto-selection ranks registry candidates and prefers agents not yet used
    in this plan. Capability mismatches on manual picks are recorded as
    warnings, not silently accepted.
    """
    registry = registry or AgentRegistry.load()
    subtasks = [dict(sub) for sub in (subtasks if subtasks is not None
                                      else decompose(title, description))]
    levels = detect_conflicts(subtasks)
    agents = dict(agents or {})
    unknown_agents = set(agents) - {sub["id"] for sub in subtasks}
    if unknown_agents:
        raise PlanError(f"manual agent assigned to unknown subtask: {sorted(unknown_agents)}")

    warnings = []
    used = set()
    assignment = {}
    for sub in subtasks:
        sid = sub["id"]
        caps = sub.get("capabilities") or classify_task(sub.get("title", title))
        if not isinstance(caps, (list, tuple)) or not all(isinstance(c, str) for c in caps):
            raise PlanError(f"{sid}: capabilities must be strings")
        sub["capabilities"] = tuple(caps)
        manual = agents.get(sid)
        if manual is not None:
            try:
                spec = registry.get(manual)
            except KeyError:
                raise PlanError(f"{sid}: unknown agent {manual!r}") from None
            if not (set(caps) & set(spec.capabilities)):
                warnings.append(
                    f"{sid}: manually selected agent {manual} shares no capability "
                    f"with the subtask {sorted(caps)}")
            candidates = [manual]
        else:
            candidates = _rank_candidates(caps, registry, harness, used)
        assignment[sid] = candidates
        used.add(candidates[0])

    level_index = {}
    for index, level in enumerate(levels):
        for sid in level:
            level_index[sid] = index

    plan_tasks = []
    for sub in subtasks:
        sid = sub["id"]
        plan_tasks.append({
            "id": sid,
            "title": sub.get("title", ""),
            "description": sub.get("description", ""),
            "capabilities": list(sub.get("capabilities") or ()),
            "depends_on": list(sub.get("depends_on", [])),
            "output": sub.get("output"),
            "agent": assignment[sid][0],
            "candidates": assignment[sid],
            "level": level_index[sid],
        })
    return {
        "schema": 1,
        "title": title,
        "harness": harness,
        "levels": levels,
        "subtasks": plan_tasks,
        "warnings": warnings,
    }


def _task_prompt(subtask, context) -> str:
    parts = [
        f"Task: {subtask.get('title', '')}",
        subtask.get("description", "") or "",
        f"Capabilities required: {', '.join(subtask.get('capabilities') or [])}",
    ]
    if context:
        parts.append("Context (already scoped to you):\n"
                     + json.dumps(context, ensure_ascii=False, default=str)[:8000])
    parts.append("Return your result as plain text. Never claim you ran a test "
                 "unless you actually ran it.")
    return "\n".join(part for part in parts if part)


def default_executor(subtask, context, agent, provider=None):
    """Model-backed executor via the existing hybrid provider router.

    Loaded on import only when actually used (no idle cost). Provider
    priorities/quotas/cooldowns live in providers.llm and are not touched
    here.
    """
    from automation.llm_providers import chat  # lazy: on-demand loading

    reply = chat(
        [
            {"role": "system", "content": agent_prompt(agent)},
            {"role": "user", "content": _task_prompt(subtask, context)},
        ],
        provider=provider,
    )
    if not isinstance(reply, str) or not reply.strip():
        raise RuntimeError("provider returned an empty reply")
    return reply.strip()


def _sanitize(error) -> str:
    from automation.llm_providers import sanitize_error  # lazy
    try:
        return sanitize_error(error)
    except Exception:  # noqa: BLE001 - diagnostics must never break a run
        return str(error)[:300]


def _run_one(subtask, candidates, executor, context, registry, provider, retries):
    """Execute one subtask with bounded retries and agent recovery."""
    attempts = []
    max_attempts = 1 + max(0, int(retries))
    for index in range(max_attempts):
        agent = registry.get(candidates[min(index, len(candidates) - 1)])
        scoped = isolate_context(context, agent)
        started = time.monotonic()
        try:
            output = executor(subtask, scoped, agent, provider)
            if isinstance(output, dict):
                output = output.get("output")
            if not isinstance(output, str) or not output.strip():
                raise RuntimeError("executor returned empty output")
            return {
                "status": "ok",
                "agent": agent.id,
                "output": output,
                "attempts": attempts,
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        except Exception as error:  # noqa: BLE001 - per-subtask isolation
            attempts.append({
                "agent": agent.id,
                "error": _sanitize(error),
                "duration_ms": int((time.monotonic() - started) * 1000),
            })
            logger.warning("Subtask %s attempt %s failed via %s: %s",
                           subtask["id"], index + 1, agent.id, attempts[-1]["error"])
    return {
        "status": "failed",
        "agent": attempts[-1]["agent"] if attempts else None,
        "output": "",
        "attempts": attempts,
        "duration_ms": sum(a["duration_ms"] for a in attempts),
    }


def _save_run(state, history_dir: Path) -> Path:
    history_dir.mkdir(parents=True, exist_ok=True)
    path = history_dir / f"{state['run_id']}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False, default=str),
                   encoding="utf-8")
    tmp.replace(path)
    return path


def load_run(run_id, history_dir=None) -> dict:
    if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
        raise PlanError(f"invalid run id: {run_id!r}")
    history_dir = Path(history_dir) if history_dir else DEFAULT_HISTORY_DIR
    path = history_dir / f"{run_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PlanError(f"cannot load run {run_id}: {error}") from error
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise PlanError(f"run {run_id} has an unsupported schema")
    return data


def list_runs(history_dir=None) -> list:
    history_dir = Path(history_dir) if history_dir else DEFAULT_HISTORY_DIR
    if not history_dir.is_dir():
        return []
    runs = []
    for path in sorted(history_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("schema") == 1:
            runs.append({
                "run_id": data.get("run_id"),
                "title": data.get("title"),
                "status": data.get("status"),
                "created_at": data.get("created_at"),
            })
    runs.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return runs


def aggregate_summary(plan, results) -> str:
    """Result aggregation in dependency order, bounded in size."""
    order = [sid for level in plan.get("levels", []) for sid in level]
    lines = []
    for sid in order:
        record = results.get(sid)
        if not record:
            continue
        output = (record.get("output") or "").strip().replace("\n", " ")[:400]
        lines.append(f"[{record.get('status')}] {sid} via {record.get('agent')}: {output}")
    return "\n".join(lines)[:4000]


def run_plan(plan, *, executor=None, provider=None, context=None, registry=None,
             workers=1, retries=1, history_dir=None, run_id=None,
             initial_results=None):
    """Execute a plan level by level with bounded parallelism.

    Nothing is executed or approved outside the injected executor; the run
    is persisted after every level so a crash can be resumed with
    ``resume_run``.
    """
    if not isinstance(plan, dict) or plan.get("schema") != 1:
        raise PlanError("run_plan needs a schema-1 plan")
    registry = registry or AgentRegistry.load()
    if executor is None:
        executor = default_executor
    try:
        workers = max(1, min(int(workers), MAX_LEVEL_WORKERS))
    except (TypeError, ValueError):
        workers = 1
    try:
        retries = max(0, int(retries))
    except (TypeError, ValueError):
        retries = 0
    history_dir = Path(history_dir) if history_dir else DEFAULT_HISTORY_DIR

    by_id = {sub["id"]: sub for sub in plan["subtasks"]}
    results = dict(initial_results or {})
    run_id = run_id or f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    # H1 (SAGE): a caller-supplied run_id becomes history_dir/<run_id>.json;
    # validate it exactly like load_run() so "../" or absolute paths cannot
    # escape the history directory.
    if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
        raise PlanError(f"invalid run id: {run_id!r}")
    state = {
        "schema": 1,
        "run_id": run_id,
        "title": plan.get("title", ""),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "plan": plan,
        "results": results,
        "status": "running",
        "resumed": [],
    }

    for level in plan["levels"]:
        runnable = []
        for sid in level:
            if sid in results and results[sid].get("status") == "ok":
                continue  # resume: already done
            sub = by_id[sid]
            deps_ok = all(results.get(dep, {}).get("status") == "ok"
                          for dep in sub.get("depends_on", []))
            if deps_ok:
                runnable.append(sub)
            else:
                results[sid] = {
                    "status": "skipped",
                    "agent": None,
                    "output": "",
                    "attempts": [],
                    "duration_ms": 0,
                    "reason": "dependency failed",
                }
        if not runnable:
            state["results"] = results
            state["status"] = _overall_status(results)
            _save_run(state, history_dir)
            continue

        def execute(sub):
            return sub["id"], _run_one(
                sub, sub["candidates"], executor, context, registry, provider, retries)

        if workers == 1 or len(runnable) == 1:
            for sub in runnable:
                sid, record = execute(sub)
                results[sid] = record
        else:
            with ThreadPoolExecutor(max_workers=min(workers, len(runnable))) as pool:
                for sid, record in pool.map(execute, runnable):
                    results[sid] = record

        # Persist after every level: crash-resumable, observable.
        state["results"] = results
        state["status"] = _overall_status(results)
        _save_run(state, history_dir)

    state["results"] = results
    state["status"] = _overall_status(results)
    state["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    path = _save_run(state, history_dir)
    return {
        "run_id": run_id,
        "title": state["title"],
        "status": state["status"],
        "levels": plan["levels"],
        "results": {
            sid: {**{k: v for k, v in rec.items() if k != "output"},
                  "output_preview": (rec.get("output") or "")[:200]}
            for sid, rec in results.items()
        },
        "summary": aggregate_summary(plan, results),
        "history_path": str(path),
        "auto_approved": False,
    }


def _overall_status(results) -> str:
    statuses = {rec.get("status") for rec in results.values()}
    if statuses and statuses <= {"ok"}:
        return "ok"
    if "failed" in statuses:
        return "failed"
    return "partial"


def resume_run(run_id, *, history_dir=None, **run_kwargs):
    """Re-run only non-ok subtasks of a previous run; merge and persist."""
    history_dir = Path(history_dir) if history_dir else DEFAULT_HISTORY_DIR
    state = load_run(run_id, history_dir)
    plan = state["plan"]
    prior = state.get("results", {})
    # All prior results pass through: ok subtasks are skipped by run_plan,
    # non-ok ones are re-executed and overwrite their old records.
    report = run_plan(
        plan,
        history_dir=history_dir,
        run_id=run_id,
        initial_results=prior,
        **run_kwargs,
    )
    # Record the resumption for observability.
    updated = load_run(run_id, history_dir)
    updated.setdefault("resumed", []).append(
        time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    _save_run(updated, history_dir)
    return report
