# Local ASH API

The standard-library HTTP server binds to `127.0.0.1` by default. It accepts
loopback Host headers and same-origin JSON writes. There is no account/login
authentication; selected write and private image-history routes also require a
per-server session token embedded in the UI. Other local applications may still
reach loopback and should be treated as trusted software. Keep the server
loopback-only.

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
| `POST` | `/api/images/generate` | Generate with a selected adapter; JSON body: `{"prompt":"...","size":"1024x1024","provider":"pollinations","confirm":true}` |
| `GET` | `/api/images/history?limit=50` | List recent local image metadata and prompts (session token required) |
| `POST` | `/api/images/history/delete` | Delete one image and its history row; body: `{"image_id":1,"confirm":true}` |
| `GET` | `/generated/<name>` | Serve a locally generated image |

`/api/status` never fails on corrupt runtime state: it returns zeroed counts
plus a `state_error` string instead of taking the UI offline. The server
refuses to bind to any non-loopback host.

Requests are capped at 16 KB. POST requests require `Content-Type:
application/json`; invalid bodies and cross-origin requests receive an error
status. Chat/provider failures are returned as a sanitized assistant message.
The interface polls status and state but never caches `/api/*` responses.

Image-generation and image-history requests require the per-server session
token; writes also require same-origin JSON. Generated files stay in
`generated/`. Their prompts and safe metadata are stored in the local SQLite
database at `automation/state/images.db` (override with `ASH_IMAGE_DB`). The
database file is restricted to owner read/write permissions but is not
encrypted. Removing an image requires a second explicit confirmation in the UI
and deletes only
its generated file and
matching history row.

## Example

```sh
curl http://127.0.0.1:8765/api/status
curl -X POST http://127.0.0.1:8765/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Summarize my current task state"}'
```

Proposal approval records review state. Applying approved code remains a
separate CLI action (`python dev.py apply ...`) and creates a backup first.
