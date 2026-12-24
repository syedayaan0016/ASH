# Free & Open-Source AI Ecosystem Inventory

Date: 2026-12-22 · Read-only research · Companion to `docs/AI_INFRASTRUCTURE_AUDIT.md`
No candidate is installed, downloaded or wired by this document.

## Verification levels

- **V** - verified in this audit from the project's own pages/repository.
- **R** - verified in existing ASH local research; source and date named.
- **N** - not independently verified in this audit; check the official page,
  license file and weights card before adoption.

Existing local research reused here: `~/projects/titan-research/GITHUB_CAPABILITY_RESEARCH.md`
(2026-12-11), `mcp_hub/agent_skill_catalog.json` (2026-12-20),
`shared/skills/skills_index.json` (2026-12-22), `docs/FREE_INFRASTRUCTURE_INVENTORY.md`
(2026-12-18) and the five design-skill clones reviewed on 2026-12-22.

## Classification

**A** fully open source · **B** open weights under a separate/limited license ·
**C** proprietary with a permanent free tier · **D** trial/credits that expire ·
**E** paid-only, reference-only or unsuitable · **F** unsuitable.

A free tier is never "unlimited free inference". Quotas change; ASH's registry
numbers are conservative estimates, not provider guarantees.

## 1. Autonomous coding agents

| Candidate | Repo | License | Class | Notes | Ver. |
|---|---|---|---|---|---|
| OpenHands | github.com/OpenHands/OpenHands | MIT | A | Container-first; desktop-class; reference/experiment only | R |
| Aider | github.com/Aider-AI/aider | Apache-2.0 | A | Terminal pair programmer, git-native, works with local models | V |
| Cline | github.com/cline/cline | Apache-2.0 | A | VS Code agent | N |
| Goose | github.com/block/goose | Apache-2.0 | A | Local extensible agent | N |
| SWE-agent | github.com/SWE-agent/SWE-agent | MIT | A | Research benchmark agent | N |
| Continue | github.com/continuedev/continue | Apache-2.0 | A | IDE assistant; has paid hub | N |

ASH fit: none is a runtime dependency. Aider-style git-native loops are the best
external reference for TITAN; OpenHands was already ranked reference-only.

## 2. Coding and reasoning models (open weights)

| Candidate | Source | License | Class | Commercial | Phone fit | Ver. |
|---|---|---|---|---|---|---|
| Qwen2.5-Coder 0.5/1.5/7/14/32B | QwenLM | Apache-2.0 | A | Yes | 1.5B Q4 yes; 7B tight | V |
| Qwen2.5-Coder 3B | QwenLM | Qwen Research | B | Restriction | yes | V |
| DeepSeek-Coder-V2 | deepseek-ai | DeepSeek license | B | Review terms | 16B+ no | N |
| StarCoder2 3/7/15B | BigCode | OpenRAIL-M | B | With use restrictions | 3B maybe | N |
| Llama 3.3 70B | Meta | Llama 3.3 Community License | B | With MAU/attribution terms | No | N |
| Gemma 2 2B/9B | Google | Gemma Terms | B | With use restrictions | 2B yes | N |
| Mistral Codestral | Mistral | Mistral Non-Production License | E | Non-commercial | n/a | N |

## 3. Free hosted model inference (proprietary platforms)

| Candidate | Platform | Class | Free allowance | Ver. |
|---|---|---|---|---|
| Groq | api.groq.com | C | ASH estimate 30 rpm / 1000 day | R |
| Google Gemini API | AI Studio | C | Free tier, model/region dependent | R |
| OpenRouter | openrouter.ai | C | Free `:free` models; ASH estimate 20 rpm / 50 day | R |
| Cloudflare Workers AI | Cloudflare | C | 10k Neurons/day published; not tracked by ASH | R |
| SambaNova Cloud | sambanova.ai | C | Free tier, 20 rpm estimate | R |
| GitHub Models | GitHub | C | Rate-limited free playground | N |
| Hugging Face Inference | HF | C/D | Monthly credits; may expire | N |
| Mistral La Plateforme | Mistral | C | Free experimental tier | N |
| Together / Cerebras | hosted | C | Free/trial allowances vary | N |

All are proprietary platforms: they are **not** completely free. ASH already
integrates five of them and never requires one. Sending prompts to them is a
privacy decision; `ASH_LOCAL_ONLY=1` removes them.

## 4. Local LLM runtimes

| Candidate | Repo | License | Class | Android/Termux | Ver. |
|---|---|---|---|---|---|
| llama.cpp | github.com/ggml-org/llama.cpp | MIT | A | ARM64 CPU works; fits small models | N |
| Ollama | github.com/ollama/ollama | MIT | A | Termux support is limited; optional paid cloud exists | R |
| MLC LLM | github.com/mlc-ai/mlc-llm | Apache-2.0 | A | GPU-oriented | N |
| llamafile | github.com/Mozilla-Ocho/llamafile | Apache-2.0 | A | Single binary | N |
| vLLM | github.com/vllm-project/vllm | Apache-2.0 | A | Server GPU; not for phone | N |
| LM Studio | lmstudio.ai | Proprietary | E | Desktop; free but closed | N |

6 GB RAM reality: 1-3B Q4 GGUF (≈0.7-2 GB) is the reliable range; 7B Q4
(≈4.5 GB) risks Android killing the app. ASH already speaks to llama.cpp and
Ollama over loopback.

## 5. Android and cross-platform development

| Candidate | Repo | License | Class | Ver. |
|---|---|---|---|---|
| Android SDK / build tools | developer.android.com | Apache-2.0 (tools) | A | N |
| Kotlin | github.com/JetBrains/kotlin | Apache-2.0 | A | N |
| Gradle | github.com/gradle/gradle | Apache-2.0 | A | N |
| Flutter | github.com/flutter/flutter | BSD-3-Clause | A | N |
| React Native | github.com/facebook/react-native | MIT | A | N |
| Capacitor | github.com/ionic-team/capacitor | MIT | A | N |
| Expo | github.com/expo/expo | MIT | A | R |
| Termux / proot-distro | github.com/termux | GPL-3.0 family | A | N |

ASH already ships a WebView wrapper; Flutter/React Native are unnecessary
migrations and are rejected for that reason.

## 6. UI/UX and frontend generation

| Candidate | Repo | License | Class | Ver. |
|---|---|---|---|---|
| Hallmark | github.com/Nutlope/hallmark | MIT | A | V (cloned) |
| Impeccable | github.com/pbakaus/impeccable | Apache-2.0 | A | V (cloned) |
| Taste Skill | github.com/Leonxlnx/taste-skill | MIT | A | V (cloned) |
| Unslop | github.com/nattergabriel/unslop | MIT | A | V (cloned) |
| Superdesign skill | github.com/superdesigndev/superdesign-skill | MIT | A | V (cloned) |
| shadcn/ui | github.com/shadcn-ui/ui | MIT | A | N |
| Radix UI | github.com/radix-ui/primitives | MIT | A | N |
| Tailwind CSS | github.com/tailwindlabs/tailwindcss | MIT | A | N |
| Penpot | github.com/penpot/penpot | MPL-2.0 (verify) | A | N |
| Stitch | stitch.withgoogle.com | Proprietary free tier | C | N |

Five design skills are already adopted as prompt-form skills; shadcn/Radix are
reference material only because ASH has its own Liquid Glass system.

## 7. Backend, databases and hosting

| Candidate | Repo/site | License | Class | ASH use | Ver. |
|---|---|---|---|---|---|
| FastAPI | github.com/fastapi/fastapi | MIT | A | not used (stdlib server) | N |
| PocketBase | github.com/pocketbase/pocketbase | MIT | A | not used | N |
| SQLite | sqlite.org | Public domain | A | not used (JSON state) | N |
| PostgreSQL | postgresql.org | PostgreSQL license | A | not used | N |
| Supabase | github.com/supabase/supabase | Apache-2.0 | A + paid hosting | R |
| Turso / libSQL | github.com/tursodatabase | MIT | A + paid hosting | N |
| Neon | github.com/neondatabase/neon | Apache-2.0 | A + paid hosting | N |
| Cloudflare Pages/Workers | cloudflare.com | Proprietary | C | hosted mode gated | R |
| Oracle Always Free | oracle.com | Proprietary | C | not integrated | R |

ASH is loopback-only with JSON state; no database migration is justified now.

## 8. MCP servers and agent orchestration

| Candidate | Repo | License | Class | Notes | Ver. |
|---|---|---|---|---|---|
| MCP servers | github.com/modelcontextprotocol/servers | MIT/Apache-2.0 | A | Reference servers | R |
| FastMCP | github.com/jlowin/fastmcp | Apache-2.0 | A | Python MCP framework | N |
| LangGraph | github.com/langchain-ai/langgraph | MIT | A | Already researched; duplicates workforce | R |
| CrewAI | github.com/crewAIInc/crewAI | MIT | A | Duplicates workforce | N |
| AutoGen | github.com/microsoft/autogen | MIT | A | Duplicates workforce | N |
| Context7 | github.com/upstash/context7 | MIT | A | Docs MCP | R |
| GitHub MCP server | github.com/github/github-mcp-server | MIT | A | Research only | R |
| Serena | github.com/oraios/serena | GPL-3.0-or-later | E | Copyleft; not incorporated | R |

ASH's `mcp_hub` already covers discovery, permissions, validation, timeouts and
audit; new frameworks are rejected as duplicates.

## 9. Browser and computer automation

| Candidate | Repo | License | Class | Ver. |
|---|---|---|---|---|
| Playwright | github.com/microsoft/playwright | Apache-2.0 | A | R |
| browser-use | github.com/browser-use/browser-use | MIT | A | R |
| Selenium | github.com/SeleniumHQ/selenium | Apache-2.0 | A | N |
| Appium | github.com/appium/appium | Apache-2.0 | A | N |
| Maestro | github.com/mobile-dev-inc/maestro | Apache-2.0 | A | N |
| Puppeteer | github.com/puppeteer/puppeteer | Apache-2.0 | A | N |

Playwright is already present as an MCP option; browser_mcp in this app is
unauthenticated, which blocks on-device verification.

## 10. Voice, speech recognition and TTS

| Candidate | Repo | License | Class | Android/6 GB | Ver. |
|---|---|---|---|---|---|
| sherpa-onnx | github.com/k2-fsa/sherpa-onnx | Apache-2.0 | A | ARM64/Android; small int8 models | V |
| whisper.cpp | github.com/ggerganov/whisper.cpp | MIT | A | tiny/base feasible | N |
| Piper | github.com/rhasspy/piper | MIT | A | arm64; small voices | N |
| Vosk | github.com/alphacep/vosk-api | Apache-2.0 | A | Lightweight | N |
| Kokoro | github.com/hexgrad/kokoro | Apache-2.0 | A | Heavier | N |
| Android SpeechRecognizer | Android platform | Proprietary system service | C | Built-in, already used | N |

ASH already uses browser/Android speech. Offline STT/TTS is a genuine gap but a
native-module decision, not a quick dependency.

## 11. Image and video generation

| Candidate | Repo | License | Class | Phone fit | Ver. |
|---|---|---|---|---|---|
| diffusers | github.com/huggingface/diffusers | Apache-2.0 | A | Library only | N |
| ComfyUI | github.com/comfyanonymous/ComfyUI | GPL-3.0 | A, E for incorporation | Desktop GPU | N |
| Stable Diffusion WebUI | github.com/AUTOMATIC1111/stable-diffusion-webui | AGPL-3.0 | A, E for incorporation | Desktop GPU | N |
| FLUX.1-schnell | blackforestlabs.ai | Apache-2.0 weights | A | No | N |
| SDXL | Stability AI | OpenRAIL++-M | B | No | N |
| Wan2.1 video | github.com/Wan-Video/Wan2.1 | Apache-2.0 | A | No | N |
| LTX-Video | github.com/Lightricks/LTX-Video | OpenRAIL-M (verify) | B | No | N |

On a 6 GB Snapdragon phone, diffusion and video generation are not reliable;
ASH keeps its hosted image adapters and local history.

## 12. Testing, security and code quality

| Candidate | Repo | License | Class | Notes | Ver. |
|---|---|---|---|---|---|
| pytest | github.com/pytest-dev/pytest | MIT | A | In use | N |
| Hypothesis | github.com/HypothesisWorks/hypothesis | MPL-2.0 | A | Property tests | N |
| Ruff | github.com/astral-sh/ruff | MIT | A | Installed | N |
| mypy | github.com/python/mypy | MIT | A | Type checks | N |
| Bandit | github.com/PyCQA/bandit | Apache-2.0 | A | Security lint | N |
| pip-audit | github.com/pypa/pip-audit | Apache-2.0 | A | Dependency audit | N |
| detect-secrets | github.com/Yelp/detect-secrets | Apache-2.0 | A | Secret scan | N |
| Semgrep | github.com/semgrep/semgrep | LGPL-2.1 | A | CI CLI only | R |
| Trivy | github.com/aquasecurity/trivy | Apache-2.0 | A | Container scan | N |
| Syft/Grype | github.com/anchore | Apache-2.0 | A | SBOM + vuln scan | N |

Dev-only tools do not enter ASH's runtime dependency set.

## 13. Documentation and knowledge management

| Candidate | Repo | License | Class | Ver. |
|---|---|---|---|---|
| MkDocs | github.com/mkdocs/mkdocs | BSD-2-Clause | A | N |
| Material for MkDocs | github.com/squidfunk/mkdocs-material | MIT | A | N |
| Sphinx | github.com/sphinx-doc/sphinx | BSD-2-Clause | A | N |
| Docusaurus | github.com/facebook/docusaurus | MIT | A | N |
| mdBook | github.com/rust-lang/mdBook | MPL-2.0 | A | N |
| Logseq | github.com/logseq/logseq | AGPL-3.0 | A, E for incorporation | N |
| Obsidian | obsidian.md | Proprietary free personal use | C | N |

ASH documents in plain Markdown; a docs site is optional, not needed for release.

## 14. CI/CD and release automation

| Candidate | Repo/site | License | Class | Ver. |
|---|---|---|---|---|
| GitHub Actions | github.com/features/actions | Proprietary platform, free for public repos | C | R |
| pre-commit | github.com/pre-commit/pre-commit | MIT | A | N |
| release-please | github.com/googleapis/release-please | Apache-2.0 | A | N |
| semantic-release | github.com/semantic-release/semantic-release | MIT | A | N |
| Renovate | github.com/renovatebot/renovate | AGPL-3.0 (verify) | A, E for incorporation | N |
| Act | github.com/nektos/act | MIT | A | N |
| Dependabot | GitHub | Proprietary platform service | C | N |

ASH already has CI (three Python versions, launch gate, Docker, Android APK) and
pinned Actions; no new CI dependency is justified.

## Compatibility matrix (ASH / Android)

| Capability | Runs inside ASH on the phone | External/dev-only | Blocked |
|---|---|---|---|
| Small local LLM (1-3B Q4) via llama.cpp | Yes, if a runtime and weights exist | - | Weights are an owner download |
| Ollama | Adapter ready | Runtime not installed | Termux support limited |
| sherpa-onnx STT/TTS | Possible, native module needed | - | Native build decision |
| whisper.cpp / Piper | - | Cross-compiled binaries | Build effort |
| Diffusion / video models | - | Desktop GPU | Hardware |
| Coding agents (Aider, OpenHands) | - | Yes, via terminal | Desktop-class workloads |
| Dev quality tools (Ruff, Bandit, pip-audit) | - | Yes | None |
| MCP servers | Yes via mcp_hub | - | Depends on server runtime |

## Duplication report

Duplicates of existing ASH capabilities (rejected unless they add a real gap):
LangGraph/CrewAI/AutoGen vs workforce; FastMCP vs mcp_hub; shadcn/Radix/Tailwind
vs Liquid Glass; Flutter/React Native/Expo vs the WebView wrapper; Supabase/Neon/
Turso vs the JSON state store (no DB need yet); ComfyUI/SD WebUI vs hosted image
adapters (but local image generation is a real hardware gap); Android
SpeechRecognizer vs the existing browser/Android voice path (offline STT is the
real gap); Obsidian/Logseq vs Markdown docs.

## Ranked implementation shortlist

| Rank | Candidate | Why | Cost | Decision |
|---|---|---|---|---|
| 1 | Task-aware routing + explainable decision (ASH) | Highest reliability/quality gain, no new dependency | Dev time only | Propose to SAGE |
| 2 | Circuit breaker + fallback metrics (ASH) | Reliability under provider failure | Dev time only | Propose to SAGE |
| 3 | Hardware-aware local model recommendation (ASH) | Makes local mode honest on 6 GB | Dev time only | Propose to SAGE |
| 4 | Dev-only quality tools: Bandit, pip-audit, Hypothesis | Security/test depth, no runtime cost | Dev time only | Safe to add to dev requirements after owner approval |
| 5 | Aider as an external TITAN workflow | Proven coding-agent pattern | ₹0 | Reference; no dependency |
| 6 | sherpa-onnx offline STT/TTS | Real offline gap | Native build + storage | Owner decision |
| 7 | Small Qwen2.5-Coder 1.5B GGUF | Local coding help | Weights download | Owner decision |
| 8 | MkDocs Material docs site | Release docs polish | Dev time only | Optional |
| 9 | Anything duplicating §Duplication report | - | - | Reject |

## Estimated hardware and operating costs

- All Class A self-hosted items: ₹0 license; only storage, electricity and the
  owner's time. Local 1.5B model ≈ 1 GB storage, 1-1.5 GB RAM while loaded.
- Class C free tiers: ₹0 within quota, no SLA, terms and quotas change; paid
  overage is **disabled by default** in ASH.
- No subscription, credit card or paid inference is required by this plan.

## Proposed integration architecture

```
ASH core (unchanged)
├── providers/            existing 11 adapters + quota + cooldown
│   └── NEW routing.py    pure task-aware scorer -> RouteDecision (no I/O)
├── mcp_hub/              existing tools, permissions, audit (unchanged)
├── automation/workforce/ existing specialists + per-run budgets
└── optional modules (owner-gated)
    ├── local runtime     llama.cpp/Ollama already supported
    ├── voice             native sherpa-onnx module (decision needed)
    └── dev-only tools    Aider, Bandit, pip-audit, Hypothesis (never shipped)
```

## SAGE review package

Requires independent approval before implementation: the routing scorer and
its integration (architecture-adjacent), circuit breaker state, per-run agent
budgets, any new model provider, any native voice module, and any dependency
addition. Privacy check requested for every candidate that would receive source
code, prompts or memory. Classification: **PENDING** - no approval is claimed.

## Next executable task

Implement the pure `RouteDecision` scorer (no I/O, no provider calls) with unit
tests, then submit it to SAGE before wiring it into `LLMRouter`.
