# Local ASH API

The standard-library HTTP server binds to `127.0.0.1` by default. It accepts
loopback Host headers and same-origin JSON writes. Every `/api/*` route except
daemon control requires a random per-server session token. The UI receives the
token in its dynamically served shell; the service worker strips it before
caching. This guards browser-origin and accidental access, not hostile software
on the same device: such software can request the shell and extract the token.
There are no user accounts or tenant identities. Keep the server loopback-only
and treat other local software as trusted.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/status` | ASH version, provider availability, task/job/worker counts, and detected state divergences |
| `GET` | `/api/trace` | Context details for the most recent assistant response |
| `GET` | `/api/memory` | Saved memory items and whether persistent memory is enabled |
| `GET` | `/api/memory/export` | Export the current local memory profile |
| `POST` | `/api/memory` | Execute a `/memory` command; JSON body: `{"command":"list"}` |
| `POST` | `/api/chat` | Send a message; JSON body: `{"message":"..."}` |
| `POST` | `/api/chat/stream` | Streaming variant of `/api/chat`; JSON body: `{"message":"...", "input_mode":"text"\|"voice"}`. Returns `text/event-stream` frames (`delta`/`done`/`error`). Enabled in the UI only via `window.ASH_STREAMING` (default off); `/api/chat` is unchanged |
| `GET` | `/api/conversations` | Saved conversations (newest first), the active id and its last 30 messages (`message_limit`) |
| `POST` | `/api/conversations/new` | Create and activate an empty conversation; optional `{"title":"..."}` |
| `POST` | `/api/conversations/open` | Activate a conversation; body: `{"id":"conv_..."}` |
| `POST` | `/api/conversations/rename` | Rename; body: `{"id":"conv_...","title":"..."}` (title capped at 80 chars) |
| `POST` | `/api/conversations/delete` | Delete; body: `{"id":"conv_...","confirm":true}`; returns the new active conversation when the deleted one was active |
| `GET` | `/api/workers` | Live worker registry |
| `GET` | `/api/tasks` | Persistent task records |
| `GET` | `/api/jobs` | Development job records |
| `GET` | `/api/proposals` | Proposal files and their approval state |
| `GET` | `/api/proposals/content?file=<path>` | Bounded source of one proposal (path/symlink checked; 20k chars max) |
| `POST` | `/api/proposals/decide` | Record an approval decision after syntax checking; body has `file` and `decision` (`approved` or `rejected`) |
| `POST` | `/api/tasks` | Create a task; JSON body: `{"title":"...","description":"..."}` (title required, max 200 chars) |
| `GET` | `/api/personality` | Active personality profile (mode, tone, profanity setting) |
| `POST` | `/api/personality` | Update the personality profile |
| `GET` | `/api/capabilities` | Honest provider capabilities, including image-generation support |
| `POST` | `/api/images/generate` | Generate with a selected adapter; JSON body: `{"prompt":"...","size":"1024x1024","provider":"pollinations","confirm":true}` |
| `GET` | `/api/images/history?limit=50` | List recent local image metadata and prompts (session token required) |
| `POST` | `/api/images/history/delete` | Delete one image and its history row; body: `{"image_id":1,"confirm":true}` |
| `GET` | `/generated/<name>` | Serve a locally generated image |

All `/api/*` requests require `X-ASH-Token`, except `/api/server/health` and
`/api/server/shutdown`, which use the daemon's separate control token. `/api/status`
never fails on corrupt runtime state: it returns zeroed counts and a generic
`state_error` instead of exposing filesystem details. The server refuses to
bind to any non-loopback host.

Requests are capped at 16 KB. POST requests require `Content-Type:
application/json`; invalid bodies and cross-origin requests receive an error
status. Chat/provider failures are returned as a sanitized assistant message.
The interface polls status and state but never caches `/api/*` responses.
Saved conversations keep a full local archive (capped at 2000 messages) while
the assistant's working context and the UI list expose only the last 30.
There is one active conversation per server: several browser tabs share it and
the last action wins, so the History panel re-reads the server state.

Generated image URLs use a server-session signature. Image files and local
SQLite history are restricted to owner-only permissions but are not encrypted.
The history database is `automation/state/images.db` (override with
`ASH_IMAGE_DB`). Removing an image requires a second explicit confirmation in
the UI and deletes only its generated file and matching history row.

## Example

```sh
python - <<'PY'
import re
import requests

base = "http://127.0.0.1:8765"
session = requests.Session()
html = session.get(base + "/").text
token = re.search(r'<meta name="ash-token" content="([^"]+)"', html).group(1)
headers = {"X-ASH-Token": token}
print(session.get(base + "/api/status", headers=headers).json())
print(session.post(base + "/api/chat", headers=headers,
                   json={"message": "Summarize my current task state"}).json())
PY
```

Proposal approval records review state. Applying approved code remains a
separate CLI action (`python dev.py apply ...`) and creates a backup first.
