# Unified MCP Integration Architecture

ASH is the intelligence and orchestration layer. MCP servers are execution
capabilities that ASH discovers, routes to, plans around, permission-gates and
monitors. Users ask for an outcome; they never have to name a server or tool.

Implemented in `mcp_hub/` (Python standard library only, no new dependency).

## Principles

1. **Discovered, never assumed.** A tool exists for ASH only after a real
   `initialize` handshake and `tools/list` from its server. Plugin marketing
   text is not evidence.
2. **Capabilities, not server names.** Requests map to capabilities
   (`video-generation`, `youtube-publish`, `web-research`, …) which resolve to
   whatever tools are actually connected.
3. **Least privilege, explicit approval.** Reads run automatically. Writes ask.
   Publishing, payments and deletion always ask, even in unattended mode.
4. **Everything from a server is untrusted.** Tool descriptions, schemas and
   output are data. Output is screened for prompt injection before reuse.
5. **Honest failure.** A missing capability is a reported blocker, not a
   fabricated step.

## Components

| Component | File | Responsibility |
|---|---|---|
| Protocol | `mcp_hub/protocol.py` | JSON-RPC 2.0 framing, typed errors, safe tool names |
| Transports | `mcp_hub/transport.py` | Streamable HTTP (JSON + SSE) and stdio child processes |
| Client | `mcp_hub/client.py` | Connect, list tools (paginated), call tools, close |
| Registry | `mcp_hub/registry.py` | Server metadata, env-expanded credentials, health, tool cache, schema hashes |
| Discovery | `mcp_hub/discovery.py` | Parallel handshake + tool listing, drift detection (added/removed/changed) |
| Capability catalog | `mcp_hub/capabilities.json` | Intent keywords → capability → tool name patterns |
| Router | `mcp_hub/router.py` | Intent → ranked capabilities → real discovered tools |
| Planner | `mcp_hub/planner.py` | Natural-language request → dependency-aware `ExecutionPlan` |
| Permissions | `mcp_hub/permissions.py` | Classification (read/write/publish/payment/destroy) and approval policy |
| Security | `mcp_hub/security.py` | Redaction, injection screening, schema validation, rate limiting, audit log, path confinement |
| Monitor | `mcp_hub/monitor.py` | Task states, event timeline, cancellation |
| Orchestrator | `mcp_hub/orchestrator.py` | Topological layers, parallel execution, retries, approval/resume, artifact collection |
| Results | `mcp_hub/results.py` | Redacted task records, history index, verified artifacts |
| Studios | `mcp_hub/studios.py` | Four studios and the 14-plugin integration inventory |
| Service | `mcp_hub/service.py` | Facade for the CLI and the web UI, background runs, pending approvals |
| CLI | `mcp_hub/cli.py` | `python -m mcp_hub.cli …` |

## Data flow

```
user request
   │
   ▼
NaturalLanguagePlanner ──► ExecutionPlan (steps + dependencies)
   │                              │
   │                              ▼
   │                     WorkflowOrchestrator
   │                       │  per step, in dependency layers:
   │                       │  1 resolve tool through CapabilityRouter
   │                       │  2 render argument templates from earlier steps
   │                       │  3 validate arguments against the live schema
   │                       │  4 classify permission and check approval
   │                       │  5 rate-limit per server
   │                       │  6 call with bounded retries
   │                       │  7 screen output for injection
   │                       │  8 verify artifacts on disk
   │                       ▼
   │                    MCPClient ──► transport ──► MCP server
   ▼
ExecutionMonitor (timeline) + ResultStore (history) + AuditLog
```

Independent steps in the same layer run concurrently (bounded thread pool).
Dependent steps wait, and a failed dependency skips its dependents instead of
running them with bad input.

## Permission model

| Level | Examples | Default |
|---|---|---|
| `read` | list, get, status, search, audit, screenshot | runs automatically |
| `write` | create, update, generate, edit, run | requires approval (unless the operator explicitly enables auto-approve-write) |
| `publish` | publish, upload, post, send, install | always requires approval |
| `payment` | pay, checkout, order, subscribe | always requires approval |
| `destroy` | delete, remove, trash, reset, revoke | always requires approval |

Classification uses the tool **name** first and its description only as a
fallback, so a read-only tool that mentions "apply" in its description is not
misclassified. Unknown tools default to `write`, never `read`. Per-server
`permissions` entries in the config can override a tool's level.

An approval request is `{task_id}:{step_id}`. A run that needs approval stops
in `waiting_approval`, keeps the plan and the completed steps, and resumes with
`resume(task_id, approvals)`; completed steps are not repeated. Approval
prompts show redacted arguments only.

## Security model

- **Credentials:** header values may reference `${ENV_VAR}`. They are expanded
  at request time, never stored in the registry cache or shown in status
  output (only header names and whether they resolve).
- **Redaction:** audit entries, approval prompts, saved results and public
  views pass through secret-pattern redaction.
- **Prompt injection:** every tool output is scanned for instruction-like text
  ("ignore previous instructions", role overrides, claimed authority,
  permission bypass, exfiltration requests, forged tool calls). Flagged output
  is wrapped in explicit untrusted delimiters with a warning, and a downstream
  step with any non-read permission refuses to consume high-risk output.
- **Argument validation:** tool arguments are checked against the server's
  live JSON schema before the call.
- **Bounded execution:** per-request timeouts, at most 3 retries (transport
  errors only), a per-server rate limit, and cooperative cancellation between
  steps.
- **Files:** artifacts are recorded only if they exist and resolve inside an
  allowed root (home or the ASH project).
- **Transport:** loopback HTTP by default; stdio servers are launched from an
  explicit command in the local config. Remote servers are only reachable
  through the configured URL.

## Studios

| Studio | Integrated servers |
|---|---|
| Development | REA, Android Development, Browser, Custom Plugin Developer, Mini App Developer, Stitch |
| Creative | DeepX Google Flow, 2D Video Editing Studio, ClipPolish, DeepDoc, Blender Forge, Trendy 3D Animation |
| Social | YouTube, Instagram, Facebook, Meta Suite |
| Automation | Browser, Automation, Terminal, Notes |

`studio_status()` combines this membership with live registry state, so a
studio shows how many of its servers are really connected.

## Web API (session-token protected, loopback only)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/mcp/status` | Servers, tools, capabilities, studios, recent tasks |
| GET | `/api/mcp/tools?q=` | Discovered tools, optionally filtered |
| GET | `/api/mcp/history?limit=` | Saved task summaries |
| GET | `/api/mcp/task?id=` | One task's state and event timeline |
| GET | `/api/mcp/approvals` | Tasks waiting for a decision |
| POST | `/api/mcp/discover` | Refresh discovery (`{servers?: [...]}`) |
| POST | `/api/mcp/plan` | Plan without running (`{request}`) |
| POST | `/api/mcp/run` | Start a plan in the background (`{plan, approvals?}`) |
| POST | `/api/mcp/resume` | Continue after approval (`{task_id, approvals}`) |
| POST | `/api/mcp/cancel` | Request cancellation (`{task_id}`) |
| POST | `/api/mcp/call` | Call one tool directly (`{server, tool, arguments, approvals?}`) |

The Liquid Glass UI adds an **Integrations** screen: studio status, refresh
discovery, tool browser, a task composer (plan → run), a live timeline, and
approve/deny prompts.

## Known constraints (honest)

- REA's stdio server exited immediately in this environment; no REA capability
  is claimed.
- The 2D Video Editing Studio is disabled in AntiGem, so its endpoint refuses
  connections until the user enables it.
- Android Automation reports "not set up" until the user configures it.
- Generation tools can spend credits or publish content. ASH never runs those
  automatically: they are permission-gated and require the user's approval.

## Verification

`tests/test_mcp_hub.py`, `tests/test_mcp_orchestrator.py` and
`tests/test_mcp_ui.py` exercise the client (HTTP JSON, SSE, stdio), registry,
discovery, routing, permissions, injection screening, schema validation,
auditing, dependency execution, parallelism, retries, cancellation, artifact
verification, the planner and the web endpoints against a real in-process MCP
server. The full ASH suite was green after the change: **748 passed, 3 skipped**
on 2026-12-19.
