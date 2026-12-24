# MCP Installation and Configuration

## Requirements

- ASH's normal Python environment (3.10+). The MCP hub uses the standard
  library only; there is nothing new to `pip install`.
- An MCP server to talk to: a local AntiGem server on this phone, an extension
  endpoint, or any MCP-compatible HTTP/stdio server.

## 1. Configure servers

Servers live in `config/mcp_servers.json` (override with `ASH_MCP_CONFIG`).

```json
{
  "servers": {
    "notes_mcp": {
      "transport": "http",
      "url": "http://127.0.0.1:8767/notes",
      "headers": {"X-Device-Id": "${ANTIGEM_DEVICE_ID}"},
      "studio": "automation",
      "timeout": 30,
      "enabled": true
    },
    "local_stdio": {
      "transport": "stdio",
      "command": ["/absolute/path/to/mcp-server", "--flag"],
      "env": {"MODE": "lazy"},
      "permissions": {"dangerous_tool": "destroy"}
    }
  }
}
```

Fields: `transport` (`http`/`stdio`), `url`, `command`, `cwd`, `env`, `headers`,
`enabled`, `timeout` (1–300 s), `description`, `studio`, and `permissions`
(tool name → `read`/`write`/`publish`/`payment`/`destroy` override).

Header and `env` values may reference environment variables as `${NAME}`.
`env` references are expanded when a stdio server starts. A server whose
credential is missing is reported as unavailable with the variable name; it is
never called with an empty or literal placeholder.

## 2. Credentials on this phone

The AntiGem local MCP servers expect the phone's local server key in
`X-Device-Id`. It is stored by the app at:

```
/data/data/ai.antigem/shared_prefs/local_server_auth.xml   (key "key")
```

Export it into the environment without printing it:

```sh
export ANTIGEM_DEVICE_ID=$(grep -o 'name="key">[^<]*' \
  /data/data/ai.antigem/shared_prefs/local_server_auth.xml | sed 's/.*>//')
```

Never commit it, paste it into a chat, or put it in this repository. ASH reads
the expanded value at request time and never writes it to its state, logs or
UI. Put the export in your shell profile if you want it to persist.

## 3. Discover tools

```sh
python -m mcp_hub.cli discover            # every enabled server
python -m mcp_hub.cli discover notes_mcp  # one server
python -m mcp_hub.cli status --json
python -m mcp_hub.cli tools note
```

Discovery stores tool metadata and schema hashes under
`automation/state/mcp/` (override with `ASH_MCP_STATE_DIR`). Re-running it
reports tools that were added, removed or whose schema changed.

## 4. Use it

```sh
# Plan only: no tool runs, no credits are spent.
python -m mcp_hub.cli plan "create a 40-second Roblox mystery video"

# Run a request. Write/publish/payment/destroy steps wait for approval.
python -m mcp_hub.cli run "save a note about the launch checklist"

# Approve a waiting step (the task id and step id are printed).
python -m mcp_hub.cli resume mcp-abc123 --approve capture

# One direct tool call.
python -m mcp_hub.cli call notes_mcp notes_list --args '{}'

# Recent task history.
python -m mcp_hub.cli history
```

The same features are in the ASH web UI under **Integrations** (servers,
studios, tools, plan → run, live timeline, approve/deny).

## 5. Permissions

| Level | Behaviour |
|---|---|
| `read` | runs automatically |
| `write` | asks; auto-approval only if the operator constructs the policy with `auto_approve_write=True` |
| `publish`, `payment`, `destroy` | always asks, even with auto-approve-write |

The CLI and UI never approve anything implicitly. `--approve STEP_ID` approves
only that step of that task.

## 6. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `HTTP 401 Unauthorized` | `ANTIGEM_DEVICE_ID` missing or stale. Re-export the current key (step 2). |
| `Extension is disabled or not loaded` | Enable the extension in AntiGem's extension manager, then discover again. |
| `MCP server closed its output` (REA) | The stdio server exited; the message now appends its redacted stderr (e.g. `node: No such file or directory`). Fix the runtime it names, then discover again; ASH marks it unavailable rather than pretending. |
| `Android Automation is not set up` | Configure the Android Automation service in AntiGem first. |
| Server shows `credentials: missing:…` | The referenced environment variable is not set. |
| Nothing discovered | Run `python -m mcp_hub.cli status --json` and read each server's health detail. |

## 7. Privacy

ASH stays on the device. A tool call is sent only to the MCP server you configured;
that server may itself talk to an external service (Google Flow, YouTube
Studio, Meta, …) under its own account. ASH does not send anything anywhere
else, and it never publishes, pays or deletes without your approval.
