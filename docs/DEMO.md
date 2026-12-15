# Presenting ASH

The fastest safe demonstration is the built-in offline demo. It uses temporary
state files, makes no network model calls, and restores every module global it
touches.

```sh
cd /path/to/ASH
python dev.py demo
```

## What the demo shows

1. **Provider router** — available providers and live cooldown status.
2. **Task lifecycle** — claim, heartbeat, approval state and desired-vs-actual divergence.
3. **Memory policy** — user memory is injectable; internal evidence is not, until promoted.
4. **Owner verification and orphan recovery** — a stale owner is classified, then recovered with exact task linkage.
5. **Structured state** — jobs, tasks and divergences in one JSON view.

The final line confirms: `Demo complete. No repository state was modified.`

## Suggested presentation flow

1. Open `README.md` and state the goal: reliable, private, Android-oriented personal AI.
2. Run `python dev.py demo` and walk through the five sections.
3. Run `python dev.py state --json` to show machine-readable state.
4. Run `python ash.py ui` and open `http://127.0.0.1:8765` to show the Liquid Glass interface; use the browser menu → Add to Home Screen to install it as a PWA.
5. Run `python -m pytest -q` and show the passing count.
6. Show `docs/ARCHITECTURE.md` and `docs/SECURITY.md` for design and safety.

## Other useful commands

```sh
python -m core.assistant       # interactive chat (needs a configured provider)
python dev.py providers        # provider availability
python dev.py jobs             # development jobs
python dev.py recover <job-id> # explicit orphan recovery
python dev.py apply <proposal> # apply an approved proposal (with backup)
```

Do not run `apply` or `recover` during a demo unless you want to demonstrate
mutating operations; both are intentionally explicit.

## Honest framing

ASH is a Python foundation, not a finished native Android app. Present it as a
reliable core with tested recovery, provider abstraction, user-controlled
memory and a clear roadmap toward Android/voice/UI milestones.
