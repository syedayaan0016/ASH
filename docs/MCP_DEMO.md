# MCP Demonstration Workflows

Each workflow says whether it was actually executed on 2026-12-19 or is a plan
you can run yourself. Generation and publishing demos are not included as
"done": they spend credits or touch accounts, so they require your approval.

## 1. Live read-only call (executed)

```sh
export ANTIGEM_DEVICE_ID=$(grep -o 'name="key">[^<]*' \
  /data/data/ai.antigem/shared_prefs/local_server_auth.xml | sed 's/.*>//')
export ASH_MCP_STATE_DIR="$TMPDIR/ash-mcp"
python -m mcp_hub.cli discover notes_mcp
python -m mcp_hub.cli call language_mcp language_list --args '{}'
```

Verified result: discovery connected to `notes_mcp` and listed its 9 tools;
`language_list` ran as a **read** (`approval: auto`) and returned the installed
languages from the app (`{"on_screen":"en", ...}`). Nothing was modified.

## 2. The same call is blocked when it writes (executed)

```sh
python -m mcp_hub.cli call language_mcp language_apply --args '{"id":"en"}'
```

Verified result: `state: waiting_approval`, `permission: publish`, with an
approval request for the step. The tool was **not** called. Approve to continue:

```sh
python -m mcp_hub.cli resume <task_id> --approve call
```

## 3. Studio and integration report (executed)

```sh
python -m mcp_hub.cli status --json
```

On this phone: **18 of 22 configured servers available, 484 tools discovered**.
All four studios are populated; see `MCP_CAPABILITY_MATRIX.md` for per-server
counts and the three unavailable integrations (REA, Android Automation, 2D
Video Editing Studio).

## 4. Plan a video without spending anything (executed)

```sh
python -m mcp_hub.cli plan "Create a 40-second Roblox mystery video"
```

The planner returns three steps in the Creative Studio:

1. `visuals` — image generation
2. `clips` — video generation (depends on visuals)
3. `edit` — video editing (depends on clips)

Nothing runs. To execute it later, use the UI's **Run plan** button or
`python -m mcp_hub.cli run …`; generation steps will ask for approval first
because they spend credits.

## 5. Approval-gated note (safe to run)

```sh
python -m mcp_hub.cli run "save a note about tomorrow's checklist"
```

The plan targets the `notes` capability. The `notes_create` call is a write, so
the task stops at `waiting_approval`; after `resume … --approve <step>` the note
is created. Run it only if you want that note.

## 6. Hermetic demo without a phone account

```sh
python -m pytest tests/test_mcp_hub.py tests/test_mcp_orchestrator.py -q
```

A real in-process MCP server (HTTP JSON, SSE, stdio) is started by the tests.
They demonstrate handshake, pagination, tool calls, schema-drift detection,
capability routing, permission enforcement, prompt-injection handling,
dependency execution, parallel steps, retry after a dropped connection,
cancellation, artifact verification and result history.

## 7. UI walkthrough

1. Open `python ash.py ui` and choose **Integrations**.
2. Press **Refresh discovery** to connect the configured servers.
3. Read the four studio cards (each server shows available/unavailable).
4. Type a request, press **Plan task**, review the steps and notes.
5. Press **Run plan**. Watch the live timeline.
6. When a step needs permission, approve or deny it. Publishing, payments and
   deletion always ask.
7. Finished tasks appear in the history endpoint and in `mcp_hub` state.

## 8. Adding a new integration

1. Add the server to `config/mcp_servers.json` (see `MCP_INSTALLATION.md`).
2. `python -m mcp_hub.cli discover <server>`.
3. If the capability catalog does not know its tools yet, add a capability in
   `mcp_hub/capabilities.json` with keywords and tool name patterns.
4. Plan a request and check that the tool is selected; run it with approval.
