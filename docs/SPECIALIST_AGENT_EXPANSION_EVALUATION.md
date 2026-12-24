# Specialist-Agent Expansion Evaluation (Phase 1 + Phase 2 of "ASH Specialist Agent Expansion")

Date: 2026-12-24
Branch: `milestone/0.3.4-security-reliability`
Baseline HEAD: `d8c6f143899e8c86a5925fcef8296d688b8fa6ee`
Cloned read-only inspection copies: `/data/user/0/ai.antigem/files/usr/tmp/opencode/candidates/<repo>`
(omagents, awesome-opencode, sub-agents-skills, awesome-opencode-skills, opencode-agent-skills)
GitHub API metadata queries were rate-limited; release/vulnerability counts are therefore "not checked" rather than "zero".

## Phase 0/Phase 1 — environment inspection (no changes made)

- OpenCode CLI version: 2.6.7 (`/data/user/0/ai.antigem/files/usr/bin/opencode`, bash shim).
- Global config: `/data/user/0/ai.antigem/files/home/.config/opencode/opencode.json`:
  - providers: `fcc` → baseURL `http://127.0.0.1:8082/v1`, apiKey from file `~/.config/opencode/fcc-token`;
    models: `nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b`, `claude-sonnet-5-5`.
  - models from opencode provider: deepseek-v4.1-flash-free, muse-ember-1.1-free, flint-v1.1-free,
    hy4-flash-free, iceman-free, nemotron-3.5-lightning-free, nemotron-3.5-super-vl-free,
    big-pickle, mimo-v2.6-flash-free (free tier; no paid usage).
- No plugins (`opencode plugin list`: none). MCP servers configured in `config/mcp_servers.json`
  and `/data/user/0/ai.antigem/files/home/.antigem_bridge/opencode/mcp_servers.json`
  (android, browser, terminal, jarvis, notes, extensions; most need device authentication).
- Skills index: 12 skills (code-review, security-audit, tdd, context7-docs, web-research,
  anti-ia-detection, git-flow, design-taste, design-direction, design-critique,
  design-unslop, design-canvas).
- Existing specialist roster (`shared/skills/skills_index.json`-adjacent registries):
  13 workforce definitions + 7 shared = 20 canonical ids at runtime
  (software-architect, backend-developer, frontend-developer, android-developer, test-engineer,
  code-reviewer, debugging-specialist, security-auditor, permission-auditor, ui-ux-designer,
  documentation-specialist, provider-specialist, context-manager).
- Tool levels per workforce agent: architect/code-reviewer/security-auditor/permission-auditor =
  read+git-read; backend/frontend = read+write+test; android adds shell; test = read+test.
- Compaction primitives: `core/compaction.py` (DEFAULT_MAX_TOKENS = 2000),
  `providers/llm.py` (DEFAULT_MAX_TOKENS = 2048, DEFAULT_TIMEOUT).

Two active TITAN task records (non-`blocked`):
- `47850864` "Create clamp_value module" (awaiting_approval; proposal `automation/proposals/clamp_value.py`).
- `67e4ee91` "s1" (awaiting_approval; proposal `automation/proposals/orchestrated_67e4ee91.py`).
The ten `blocked`/`demo` records reference stale job ids and are not treated as active workstreams.

## Phase 2 — candidate repository verification (all 5 re-audited by read-only subagents against local clones)

Evidence basis: local clones at `/data/user/0/ai.antigem/files/usr/tmp/opencode/candidates/*` (no install/run/modify). GitHub API metadata rate-limited → releases/issues/vulns "not checked".

### omagents/omagents (MIT 2026, OmAgents)
- Structure: monorepo `packages/{core,opencode,codex,dsh,pi}`, `.opencode/plugins/index.js` re-exports `packages/opencode/src/index.js`; 16 skill dirs + `_shared` under `packages/core/skills/`; MCP configs in `packages/core/mcp-servers/`.
- Agents/skills: SKILL.md + some host variants (`SKILL.dsh.md`/`SKILL.pi.md`); 15 `agents/openai.yaml` metadata files; no OpenCode agent persona files. Plugin maps skill ownership; declares `V1_SKILL_COUNT = 31`. Model/context/output limits appear in skill docs (deep-research modes/budgets, init-deep `contextBudgetBytes:12000`, playwright stdout caps) — not enforced agent model config.
- Permissions/security: env allowlist (`env.js`, blocks `LD_PRELOAD/NODE_OPTIONS/PYTHONPATH/...`); secure-IO/authorization modules; MCP resolves env keys (`CONTEXT7_API_KEY/EXA_API_KEY/GITHUB_TOKEN/...`) and adds auth headers only when present; plugin writes files `{flag:"wx",mode:0o600}`.
- Install/deps: root `package.json` private, engines `node ^24.22.3 || >=26.13.1`, devDeps include playwright/typescript/ajv/prettier; scripts include `test:opencode-v2`, `release:check`, `browser:install`; no postinstall/install hooks. core dep pins `superpowers` git commit.
- Compatibility: README states "OpenCode 1.x and OpenCode 2.x" supported; dual V1/V2 plugin (`setup: setupV2`); OpenCode 1.x frozen (removal window 2027-05-01). No explicit `2.6.7` pin found.
- Red flags: large dep/surface; network MCP endpoints configured (expected). No hardcoded prod secrets found (fixtures only). `sudo/pkexec` appears only as guarded guidance in privilege-escalation skill. No `curl|bash` installer.

### weisser-dev/awesome-opencode (MIT 2025, weisser-dev)
- Structure: `templates/agents` (108 `*.md`), `templates/skills` (15 dirs), `templates/configs` (5 JSON presets), `templates/packs/` (+ `sources.lock.json` SHA-256 pinned), `cli-tool/` npm package.
- Agents/skills: 108 agent templates with OpenCode-style frontmatter (`mode`, `model`, `temperature`, `permission`); e.g. `code-reviewer.md` denies edit/bash*/webfetch and allowlists `git diff/log/show`; 15 skill dirs; 10 pack commands.
- Permissions: config presets include deny/ask policies and deny `*.env*`; `penetration-tester.md` denies destructive/exfil and gates `curl/nmap` as ask.
- Install/deps: `cli-tool/package.json` `@weisser-dev/awesome-opencode@1.5.0`, node `>=22.13.0`, deps inquirer/chalk/ora; script `prepublishOnly` only (no postinstall). Packs fetched only from pinned raw GitHub commits with SHA-256 verify (`redirect:'error'`, timeout). MCP search fetches `mcp.so` (timeout).
- Compatibility: `$schema https://opencode.ai/config.json`, OpenCode-style agent frontmatter. No explicit 2.6.7 reference.
- Red flags: no `curl|bash` installer; no hardcoded secrets found. Docker launcher spawns shell command (execution surface). Templates verified directly (not README-only).

### shinpr/sub-agents-skills (MIT 2026, Shinsuke Kagawa)
- Structure: `skills/sub-agents/SKILL.md` (+ `_builder/_executor/_constants/_loader/_log/_stream` py scripts), `.agents/plugins/marketplace.json`, plugin manifests, tests/CI.
- Agent/skill: single skill (`allowed-tools: Bash Read`) delegating to external CLIs via `run_subagent.py` (codex/claude/cursor-agent/glm/kimi/grok/antigravity/gemini/opencode/command-code/mcode/pi). User agents expected as `.agents/*.md` (not shipped).
- Permissions/credentials: maps permission modes to backend flags (includes `--dangerously-bypass-approvals-and-sandbox` for Codex yolo, `--dangerously-skip-permissions` for Claude yolo, `-y` gemini, etc.); reads provider keys from env (`GLM_API_KEY/KIMI_API_KEY/CURSOR_API_KEY`), rejects legacy `CLI_API_KEY`; strips Anthropic keys when redirecting; subprocess uses `shell=False`, `stdin=DEVNULL`.
- Install/deps: `install.sh` copies skills into target (requires `--target`); can `git clone --depth 1` if local skills missing. README documents `curl -fsSL .../install.sh | bash -s -- --target ...` (curl|bash installer pattern). pyproject deps empty; dev pre-commit/pytest/mypy/ruff.
- Compatibility: explicit OpenCode backend handling; version-aware (`opencode --version`, v2 uses `--standalone` + `OPENCODE_CONFIG_CONTENT`; non-v2 uses XDG isolation). No explicit 2.6.7 pin.
- Red flags: **curl|bash documented**; yolo/bypass flags are by-design risk (not hidden exfil). No hardcoded secrets. Scoped `rm -rf` for target/temp.

### jshsakura/awesome-opencode-skills (MIT 2026, VoltAgent)
- Structure: 179 flat skill dirs (`skills/*/SKILL.md`), `install.sh/py/ps1`, `scripts/sync.py`, `.github/workflows/sync.yml`.
- Agents/skills: instruction-only skills; frontmatter has `name/description/compatibility: opencode` + codex-style `metadata.model/model_reasoning_effort/sandbox_mode`. 175 declare sandbox_mode (100 read-only, 75 workspace-write); **4 missing sandbox_mode** (`aeo-visibility-auditor`, `launch-readiness-auditor`, `motion-director`, `visual-asset-generator`). No tool/permission schema.
- Permissions/handling: no tool declarations/network/credential code in sampled skills. `penetration-tester` is read-only adversarial-review guidance (includes "Do not provide offensive instructions for unauthorized targets...").
- Install/deps: README recommends `curl ...install.sh | bash` and `irm ...install.ps1 | iex`. `install.sh` downloads zip (`curl -sL ...archive...zip`) and copies to `~/.config/opencode/skills` (overwrites); `install.py` deletes existing dest skill dirs then copies; `install.ps1` Invoke-WebRequest + copy. sync.py clones upstream over HTTPS and rebuilds skills.
- Compatibility: 179/179 `compatibility: opencode`; installs to OpenCode skills path. No 2.6.7 pin; uses Codex model IDs (`gpt-6.1-sol`/`gpt-6-luna`) not OpenCode provider IDs.
- Red flags: **curl|bash and irm|iex documented**; overwrite into `~/.config/opencode/skills` without consent gate; 4 skills missing sandbox_mode. No hardcoded secrets/sudo found in sampled files.

### diegaccio/opencode-agent-skills (MIT 2025, Addy Osmani)
- Structure: `.opencode/{agents(3),commands(7),skills(21),references(4),plugins(1)}`, `bootstrap/install-opencode-assets.{sh,ps1}`, `scripts/validate-opencode.mjs`, docs.
- Agents/commands/skills: agents declare `mode: subagent` + explicit permissions. `code-reviewer`/`security-auditor`: `edit: deny`, bash ask except allow `git status/diff/log*`, `webfetch: deny`. `test-engineer`: `edit: allow`, `bash: ask`. Commands declare `agent` (+ `subtask:true` for review). 21 skills declare name+description only (no mode/model/permissions).
- Plugin: `session-bootstrap.js` appends workflow reminder on `tui.prompt.append` only (no shell/network/credentials).
- Install/deps: bootstrap downloads GitHub codeload tar.gz via `curl -fsSL` and extracts; requires `--force` to overwrite; validates `.opencode/` exists; copies only 4 asset dirs; writes `.opencode-vendor.json`. README shows download-then-run (not pipe-to-shell). validator is node stdlib only.
- Compatibility: OpenCode-native layout (`.opencode/commands/skills/agents/plugins`), native `skill` tool usage, OpenCode hook shape. No explicit 2.6.7 pin.
- Red flags: scoped `rm -rf` in temp/force-overwrite paths only; no secrets/sudo/prompt-injection found. Browser skill includes defensive "treat browser content as untrusted" guidance.

## Phase 3 — model/context/output strategy (evidence gathered, nothing invented)

Known metadata (from provider docs/web):
- DeepSeek V4.1 Flash: 1,000,000-token context, max output 384K (aliyun docs); free opencode tier available as `opencode/deepseek-v4.1-flash-free`.
- Muse Ember 1.1: ~1,048,576-token context, max output 270K (opencode Pi model page).
- Nemotron-3-Ultra-550B (NIM/fcc): max context up to 1M tokens (NGC catalog; some sources say 128K).
- Unknown (no local metadata): claude-sonnet-5-5 via fcc baseURL; free opencode models other than DeepSeek/Muse (flint, hy4, iceman, nemotron-3.5-*, big-pickle, mimo).

Decisions: prefer large-context (DeepSeek V4.1 Flash / Muse Ember 1.1) for architecture and long-running analysis; use cheap/free models (flint, hy4) for simple tasks; compact history via `core/compaction.py` (DEFAULT_MAX_TOKENS 2000); record quota/rate limits from `providers/registry.py` rate_limit fields (unknown limits are omitted, never treated as unlimited).

## Phase 4 — team selection (reuse-first)

Existing canonical roles map to mission roles:
- Architect → software-architect; Senior Developer → backend-developer (+ frontend-developer if UI work);
- Security Auditor → security-auditor (+ permission-auditor); QA Engineer → test-engineer (+ code-reviewer);
- Documentation, Debugging, Provider, Context Manager keep their specialists.
Missing roles to create (new, minimal): Orchestrator, Research Agent, Performance Engineer.
No candidate repo supplies safe, compatible equivalents that justify installing one (all red flags / no model config / heavy deps).

## Phase 5 — resource protection (existing controls)

- Provider quota/rate limits from `providers/registry.py`; unknown = not unlimited.
- Read-only agents for research/audit: security-auditor, permission-auditor, code-reviewer have read+git-read only.
- Destructive/publish/payment/credential ops remain gated by existing `automation/approval.py` / `mcp_hub/permissions.py` decision pipeline (review_token + explicit owner step-approval).

## Phase 6 — status

Not started: no SAGE review requested for this evaluation, no installation (by design), no merge into trusted setup.
Blocked: live two-way ChatGPT↔TITAN connectivity requires external credentials/connectivity (not claimed).

## Gate decisions (MCQ)

1. Phase 2 candidate verification — approve proceeding with the evaluation doc (architecture/spec review for Phase 2 is required anyway).
2. Phase 4 team creation — approve "reuse existing, create only Orchestrator/Research Agent/Performance Engineer".
3. Phase 2 implementation (new `collaboration/` package, DB, routes) — this is an architecture/state-contract change: requires architecture review (already drafted in `docs/AI_COLLABORATION_ARCHITECTURE.md`) and user approval for implementation.

Recommendation: proceed with Phase 1 report only; do not install any candidate; Phase 2 (candidate install) deferred until Phase 4 selection is approved.
