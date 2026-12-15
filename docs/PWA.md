# Install ASH as a PWA

ASH v0.9 is an installable Progressive Web App. The interface shell is cached
for offline opening; live chat and status still require `ash.py ui` to be
running on the phone.

## Steps

```sh
cd /path/to/ASH
python ash.py ui
```

Open **http://127.0.0.1:8765** in Chrome, then choose:

**Browser menu → Add to Home Screen / Install app**

The installed icon is named **ASH** and launches in standalone mode.

## What is cached offline

- HTML shell, CSS and JavaScript
- `manifest.json`
- 192px and 512px icons

## What is NOT cached

- `/api/chat`, `/api/status`, `/api/memory` — always live, never stale
- Provider calls — these still need a configured provider (which one depends on your environment)

## Why localhost works

Browsers treat `127.0.0.1` as a secure context, so service workers and PWA
installation work without HTTPS. The server binds only to loopback; no other
device can reach it.

## Uninstall

Remove the ASH icon from the home screen. No OS-level uninstaller is needed.
