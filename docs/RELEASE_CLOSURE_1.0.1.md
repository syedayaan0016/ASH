# ASH v1.0.1 Release Closure

Date: 2026-12-22 · Branch: `milestone/0.3.4-security-reliability` · HEAD: `d8c6f14`
Status: engineering work verified; release blocked on owner decisions (see §7).
Nothing in this pass was committed or pushed.

## 1. Repository snapshot

| Item | Value |
|---|---|
| Branch | `milestone/0.3.4-security-reliability` |
| HEAD | `d8c6f143899e8c86a5925fcef8296d688b8fa6ee` (`Update agent-state: CI green on f6fe667`) |
| Tag | `v1.0.1` → `3281c02fa1e1d7771285e18687c943cf0b8e6307`, an **ancestor** of HEAD (17 commits behind) |
| Working tree | 90 entries: **38 modified tracked files, 52 untracked paths, 0 staged** |
| Tracked diff | 38 files, +4306 / −226 lines |
| Runtime deps | `requests`, `python-dotenv` only (unchanged) |
| Version | 1.0.1 consistent across `core/__init__.py`, `pyproject.toml`, server status and README (`release_check.sh` PASS) |

Untracked areas include `mcp_hub/`, `shared/` (agents, skills, policies), `adapters/`,
`core/{design_intel,repo_intel,context_engine,token_optimizer}/`,
`core/{conversation_store,state_lock}.py`, 16 docs and 21 test modules. No work was
discarded, reset or overwritten in this pass.

## 2. Completed work (verified)

- **Design intelligence** (`core/design_intel/`, 17 attributed rules, offline
  bounded scanner, CLI): SAGE final verdict APPROVE; approved hashes recorded in
  `shared/policies/sage-review-status.md`. Later test-only timing-bound change documented there.
- **Master-mission delta** (SAGE verdict APPROVE, 2026-12-22):
  - P0 startup: busy UI port now exits 2 with a clear message instead of a traceback;
    daemon bind errors become `DaemonError`.
  - Chat rendering: safe Markdown tables and blockquotes (DOM-only, no HTML sinks).
  - Test stability: approvals race fixed; parallelism asserted server-side.
  - Skill discovery: `shared.skills.match_skills()` + `python -m shared.skills` CLI.
- **Release-closure pass** (this document):
  - Image-only send no longer silently does nothing: it explains that previews are
    local-only (`frontend/js/app.js`), with a regression assertion.
  - Security inspection of the untrusted-text → DOM path (§4).
  - Image attachment lifecycle audit (§5).

## 3. Test and release verification

| Command | Result |
|---|---|
| `bash scripts/launch_check.sh` | **PASS** — compile, `895 passed, 3 skipped` (101.12 s), ruff clean, packaging/import OK, loopback UI smoke 200 on `/`, `/js/app.js`, `/api/status`, `/api/trace`, `/api/payments/config` |
| `bash scripts/release_check.sh` | **PASS** — version 1.0.1 consistent across all four sources; tag ancestor of HEAD |
| `bash scripts/backup_restore.sh selftest` | **PASS** — backup → check → restore round-trip consistent |
| Busy-port reproduction | exit 2, clear message, **no traceback** |

## 4. Security findings: untrusted model text → chat DOM

Method: sink inventory across `frontend/js/*.js` (`innerHTML`, `outerHTML`,
`insertAdjacentHTML`, `document.write`, `eval`, `Function`), manual review of the
Markdown parser/renderer, URL handling review, and Node-executed adversarial
rendering tests (`tests/test_chat_ux.py`).

| Finding | Status | Evidence |
|---|---|---|
| Chat renderer uses no HTML sinks | **VERIFIED** | `appendInline`/`renderMarkdown` build nodes with `createElement`/`textContent` only |
| Inline tokens cannot smuggle HTML | **VERIFIED** | `<img onerror>`, `<script>`, `<svg/onload>`, `javascript:`, `data:`, `vbscript:` render as text in paragraphs, lists, quotes and table cells |
| Link handling | **VERIFIED** | Anchors only for `^https?://`, with `target=_blank` and `rel="noopener noreferrer"` |
| Chat image previews | **VERIFIED** | Raster `data:image/{png,jpeg,gif,webp}` only; SVG rejected before `img.src` |
| Other `innerHTML` in `app.js` | **VERIFIED** | All are static templates, `Number()`-coerced values, or `escapeHtml()`-escaped strings (repo card reviewed field by field) |
| Payment URL handling | **VERIFIED** | Uses the same `isLocalAssetUrl()` guard; origin is prepended |
| Contact link handling | **VERIFIED** | Only `http(s)`, `mailto:` or a validated email address |
| Defense-in-depth observation | **FIXED (behaviorally tested; re-review pending)** | Image-history and generation URLs are assigned only when `isLocalAssetUrl()` accepts a same-origin `/path`; it rejects `//host`, backslashes and control characters (browsers normalise `/\evil.com` to `//evil.com`), plus `javascript:`/`data:text`. A Node-executed test calls the real predicate with these cases. |

**SAGE coverage:** previous approvals cover specific working-tree hashes, not HEAD.
The frozen snapshot in §8 is authoritative: `app.js (84ae33f22865)` and
`tests/test_chat_ux.py (ba77a5686477)` changed since the previous review;
`chat.js (a18d094f3f9a)` and the other ten files are unchanged.

## 5. Image attachment flow audit (P1)

| Aspect | Status | Evidence / note |
|---|---|---|
| Selection and lifecycle | **VERIFIED** | `attachInput` change handler, per-file processing, chip rendering, individual removal, state cleared after send |
| MIME/type validation | **VERIFIED** | Validation on the FileReader data-URL prefix with a raster allowlist, not on the file extension |
| File-size limits | **VERIFIED** | 512 KB per preview, 3 previews; text attachments 8 KB/file and 12 KB total |
| Invalid/corrupted images | **PARTIAL** | Wrong MIME and unreadable files are rejected; a valid-prefix but corrupt image still renders as a broken thumbnail (no `img.onerror` cleanup) |
| Upload/request handling | **VERIFIED by design** | Previews are never transmitted; `outgoingMessage()` excludes them; the chat API is text-only |
| Error states and recovery | **VERIFIED** | FileReader failures and duplicate previews produce explicit messages; image-only send now explains why nothing was sent |
| Memory and duplicate prevention | **PARTIAL** | Duplicates are prevented (name + data URL), and attachment state is now cleared on send, conversation clear and conversation switch. Previews remain in message bubbles while the DOM keeps up to 200 messages: worst case is hundreds of MB with 3 × 512 KB previews per message. Needs a browser-validated prune before changing behaviour. |
| UI feedback and Android compatibility | **PARTIAL** | Chips, names, remove buttons and `FileReader` fallbacks are present; actual WebView behaviour is **UNVERIFIED** because `browser_mcp` is unauthenticated here |

No new dependency was added.

## 6. Remaining engineering checks

| Check | Status | Evidence |
|---|---|---|
| Busy-port startup | **VERIFIED (foreground); PARTIAL (daemon)** | Foreground exits 2 with guidance, no traceback. Daemon against an ASH endpoint reports `unmanaged-port` and exits 2; against an arbitrary non-ASH listener it returns `starting` (exit 0) and the bind error surfaces in the child log and later `--status`. No traceback in any path. |
| Backup/restore integrity | **VERIFIED** | `backup_restore.sh selftest` PASS |
| Skill discovery determinism | **VERIFIED** | Set-based scoring, `(-score, id)` ordering, no I/O beyond the index; SAGE verified |
| Release version consistency | **VERIFIED** | `release_check.sh` PASS |
| Test stability | **VERIFIED** | Two load-sensitive flakes fixed (approvals race, wall-clock parallelism) and timing bounds deflaked; launch gate green |
| Packaging and launch checks | **VERIFIED** | Wheel install + import and UI smoke in `launch_check.sh` |

## 7. Blocker register (owner decisions)

| Blocker | Exact requirement | Minimum owner decision |
|---|---|---|
| On-device browser validation (item 29) | `browser_mcp` returns `Unauthorized`; the in-app browser must be authenticated | Sign in / enable browser access for the agent |
| Live streaming verification (item 21) | A live provider key and consent to use it; `window.ASH_STREAMING` stays OFF until then | Provide a key or authorize a live run |
| Per-agent execution controls (item 25) | Architecture for starting workforce runs from the UI plus an LLM spending budget | Approve or deny the architecture and budget |
| Hosted/public deployment (item 31) | Hosted-mode authentication model and operator identity | Decide hosted vs local-first-only |
| Legal/privacy review (item 33) | Operator identity and contact for privacy/terms | Provide identity/contact and approve the terms |
| Commit/push/release (items 32 and Git) | Owner approval for the 85-entry tree; SAGE final release sign-off | Authorize commit/push and the release tag |

## 8. SAGE review handoff

Scope: this closure package. Review the following hashes (12-char prefixes):

```
a18d094f3f9a frontend/js/chat.js
84ae33f22865 frontend/js/app.js
4d51b5d75bef frontend/css/components.css
658d6feed5bb ash.py
9ca77aef23b5 ash_ui/daemon.py
dcef4f927845 shared/skills/__init__.py
ccaed676b11a shared/skills/__main__.py
ba77a5686477 tests/test_chat_ux.py
a8a2e418dc58 tests/test_ash_cli.py
bd815e39262b tests/test_mcp_ui.py
c1fb763cf369 tests/support_mcp.py
e41849e7efee tests/test_mcp_orchestrator.py
```

Previous SAGE verdict on the earlier snapshot: APPROVE WITH CONDITIONS (all
non-blocking for a local-first release). Disposition:
1. Owner decisions (§7) - **BLOCKED**, unchanged.
2. Freeze the tree - the 12 files above are frozen; the wider tree also contains
   concurrent work by another actor (`providers/routing.py`,
   `tests/test_route_decision.py`, 15 tests) that is not part of this package.
   The 895-test run includes those 15; without them it is 880 passed + 3 skipped.
3. Correct counts and the daemon claim - **DONE** (§1, §6).
4. URL scheme check - **DONE**: `isLocalAssetUrl()` rejects `//host`, backslashes
   and control characters, with a Node-executed behavioural test.
   Non-blocking attachment-state defect - **DONE**: state cleared on send, clear
   and switch.
5. Real-device WebView validation - **BLOCKED** (browser unauthenticated).

Previous findings and resolutions: design-intel conditions (all resolved, final
APPROVE); master-mission delta (APPROVE); design-intel timing flake (bounds raised,
documented as a test-only post-approval note). Classification of this package:
**PENDING** until the independent SAGE review returns; no approval is assumed.

## 9. Next executable task

Final focused SAGE review of the frozen snapshot above (only `app.js` and
`tests/test_chat_ux.py` changed since the last review: URL scheme guards and
attachment-state reset). After its verdict, the next unblocked engineering work
is the hybrid-AI routing scorer described in `docs/AI_INFRASTRUCTURE_AUDIT.md`;
everything else in the blocker register needs an owner decision.
