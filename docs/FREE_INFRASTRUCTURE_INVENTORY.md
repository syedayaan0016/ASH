# ASH Free Infrastructure Inventory

Purpose: keep ASH independent of any single AI company, paid API or cloud account.
Status as of 2026-12-18. **No account is claimed as created and no quota is
invented here**: any allowance not verified from the official provider page is
marked "verify at registration". Codes in the source of truth: `.env.example`
and `providers/registry.py`.

Status values: AVAILABLE (usable now), CLAIMED (owner confirmed), PENDING (needs
owner authorization/verification), REJECTED (not suitable), NOT VERIFIED.

| Provider | Category | Free benefits | Registration | Eligibility | Expiration | Payment details | Commercial use | Integration | Backup | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| Ollama (local) | AI inference | Free, runs on device | None (`ollama serve`) | Any | None | Not required | Local use | Implemented (`providers/llm.py`, `OLLAMA_*`) | llama.cpp | AVAILABLE when a model fits device RAM |
| llama.cpp (local) | AI inference | Free, runs on device | None (OpenAI-compatible endpoint) | Any | None | Not required | Local use | Implemented (`LLAMACPP_*`) | Ollama | AVAILABLE when a model fits device RAM |
| Google Gemini API | AI inference | Free tier exists; current quota verify at registration | API key in AI Studio | Individual | Provider-defined | Verify | Verify provider terms | Implemented (`GEMINI_API_KEY`) | Groq / local | PENDING owner key |
| Groq | AI inference | Free tier exists; current quota verify at registration | API key | Individual | Provider-defined | Verify | Verify provider terms | Implemented (`GROQ_API_KEY`) | Gemini / local | PENDING owner key |
| Cloudflare Workers AI | AI inference | Free allowance exists; verify current quota | Account ID + API token | Individual | Provider-defined | Verify | Verify provider terms | Implemented (`CLOUDFLARE_WORKERS_AI_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`) | SambaNova | PENDING owner key |
| OpenRouter | AI inference | Free models exist; verify current list/quota | API key | Individual | Provider-defined | Verify | Verify provider terms | Implemented (`OPENROUTER_API_KEY`) | Groq | PENDING owner key |
| SambaNova | AI inference | Free tier exists; verify current quota | API key | Individual | Provider-defined | Verify | Verify provider terms | Implemented (`SAMBA_NOVA_API_KEY`) | Gemini | PENDING owner key |
| GitHub Student Developer Pack | Developer benefits | Bundle of partner benefits | Student verification | Student | Benefit-dependent | Not required | Per partner terms | Not integrated | — | CLAIMED ELIGIBILITY (owner approved); individual benefits unclaimed |
| Cloudflare Pages | Hosting | Free plan exists; verify | Account | Individual | None for free plan | Verify | Verify | Not integrated (ASH is loopback-only) | Oracle Always Free | PENDING owner decision on hosted mode |
| Cloudflare Workers | Compute | Free plan exists; verify | Account | Individual | None for free plan | Verify | Verify | Not integrated | Oracle Always Free | PENDING |
| Cloudflare R2 / D1 | Storage / DB | Free tiers exist; verify | Account | Individual | Provider-defined | Verify | Verify | Not integrated | Supabase / Turso | PENDING |
| Oracle Cloud Always Free | Compute | Always-free resources; verify | Account + card verification may apply | Individual | Always-free while eligible | May require card for verification | Verify | Not integrated | Cloudflare | PENDING |
| Supabase | DB | Free project tier exists; verify | Account | Individual | Provider-defined | Verify | Verify | Not integrated | Neon / Turso | PENDING |
| Neon | Postgres | Free tier exists; verify | Account | Individual | Provider-defined | Verify | Verify | Not integrated | Supabase | PENDING |
| Turso | SQLite edge DB | Free tier exists; verify | Account | Individual | Provider-defined | Verify | Verify | Not integrated | Cloudflare D1 | PENDING |
| Hugging Face | Models / inference | Free account and inference credits; verify | Account | Individual | Provider-defined | Verify | Verify | Not integrated | Local GGUF | PENDING |

## Rules for updating this file

1. Only record a benefit after reading the provider's official page; put the date.
2. Never invent quotas, credits or expiration dates.
3. Never create duplicate accounts or bypass eligibility checks.
4. Never enable paid billing without the owner's explicit authorization.
5. Keep credentials with the owner; store them only in the local `.env`
   (git-ignored), never in this file or in the repository.

## Current independence assessment

- ASH already has a provider-agnostic router with quota, capabilities, health,
  cooldowns and fallback, plus local Ollama/llama.cpp paths.
- No paid AI API is mandatory for the code to run; a local model or a free-tier
  provider key is enough.
- Remaining work is owner-gated: creating/verifying provider accounts, then
  filling keys locally and verifying the integrations end to end.
