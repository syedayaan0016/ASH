# ASH UI Architecture

The web UI is a dependency-free PWA served by the local ASH HTTP server
(`ash_ui/server.py`, stdlib `http.server`, loopback only). It talks to the
existing Python backend over `/api/*`; no backend feature is duplicated in
the frontend.

## Layout (`ASH/frontend/`)

```
frontend/
├── index.html              markup only: links CSS, loads JS in order
├── manifest.json           PWA manifest (name, icons, standalone display)
├── sw.js                   service worker (offline shell)
├── assets/
│   ├── logo.svg            brand mark (bat outline, electric blue)
│   └── icons/              icon-192.png, icon-512.png (PWA / launcher)
├── css/
│   ├── theme.css           design tokens, light mode, base layout, components
│   ├── glass.css           Liquid Glass material, assistant orb, motion
│   └── responsive.css      reduced motion, no-glass fallback, mobile ≤860px
└── js/
    ├── api.js              DOM shortcut, glass capability probe, api() fetch
    ├── chat.js             message rendering, conversation restore
    └── app.js              screens, memory, images, settings, boot
```

`frontend/__init__.py` exists only so setuptools packages the assets; the
server resolves the directory relative to the repo root in development and
inside site-packages when ASH is installed.

## Load order

`api.js` → `chat.js` → `app.js`, classic scripts with `defer`. They share the
page global scope (no bundler, no modules), so load order is the contract:
`api.js` defines `$` and `api()`; `chat.js` defines chat helpers; `app.js`
uses both at call time.

## Served paths (`ash_ui/server.py`)

Whitelisted only: `/`, `/js/{api,chat,app}.js`, `/css/{theme,glass,responsive}.css`,
`/manifest.json` (alias `/manifest.webmanifest`), `/sw.js`,
`/assets/icons/icon-{192,512}.png`. Static assets are cached by the service
worker (`ash-beta-shell-v11`); `/api/*` always goes to the network.

## Security boundaries

- Backend stays loopback-only with host validation and a session token
  injected into `index.html` (`__ASH_TOKEN__`); no API keys ever reach the JS.
- The service worker never caches `/api/` responses.
- The CSP allows only same-origin scripts and styles.

## Changing the UI

Edit the split files directly, bump the `CACHE` constant in `sw.js` when shell
files change, and run `python -m pytest tests/test_ash_ui.py -q`.
