# Local ASH API

The standard-library HTTP server binds to `127.0.0.1` by default. It accepts
loopback Host headers and same-origin JSON writes. There is no user
authentication; other local applications on the device can call this API.
Keep the server loopback-only.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/status` | ASH version, provider availability, task/job/worker counts, and detected state divergences |
| `GET` | `/api/trace` | Context details for the most recent assistant response |
| `GET` | `/api/memory` | Saved memory items and whether persistent memory is enabled |
| `POST` | `/api/memory` | Execute a `/memory` command; JSON body: `{"command":"list"}` |
| `POST` | `/api/chat` | Send a message; JSON body: `{"message":"..."}` |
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
| `POST` | `/api/images/generate` | Generate an image with a real adapter; JSON body: `{"prompt":"...","size":"1024x1024"}` |
| `GET` | `/generated/<name>` | Serve a locally generated image |

`/api/status` never fails on corrupt runtime state: it returns zeroed counts
plus a `state_error` string instead of taking the UI offline. The server
refuses to bind to any non-loopback host.

Requests are capped at 16 KB. POST requests require `Content-Type:
application/json`; invalid bodies and cross-origin requests receive an error
status. Chat/provider failures are returned as a sanitized assistant message.
The interface polls status and state but never caches `/api/*` responses.

## Example

```sh
curl http://127.0.0.1:8765/api/status
curl -X POST http://127.0.0.1:8765/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Summarize my current task state"}'
```

Proposal approval records review state. Applying approved code remains a
separate CLI action (`python dev.py apply ...`) and creates a backup first.
