# ASH Design Intelligence

Status: implemented 2026-12-22 (uncommitted; owner approval required to commit).
Scope: design-review capability shared by ASH and TITAN, plus reviewed design
skills in the load-on-demand skill library.

## 1. What was reviewed

Sources were shallow-cloned and read on 2026-12-22 in
`~/projects/titan-design-tools` (outside this repository; nothing is vendored).
Only published guidance was re-expressed; no external code is executed by ASH.

| Candidate | Repository | License | Format | Classification |
|---|---|---|---|---|
| Taste Skill | `Leonxlnx/taste-skill` | MIT | `SKILL.md` + references/assets | **ADOPT** (prompt form) |
| Hallmark | `Nutlope/hallmark` | MIT | `SKILL.md` + references + optional `scripts/sloplint.mjs` (Node) | **ADOPT** (prompt form; Node lint optional) |
| Impeccable | `pbakaus/impeccable` | Apache-2.0 | `SKILL.md` + references + Rust engine CLI + hooks | **ADAPT** (prompt form; engine not built on-device) |
| Unslop | `nattergabriel/unslop` | MIT | `SKILL.md` + per-surface references (Markdown) | **ADOPT** (prompt form) |
| Superdesign | `superdesigndev/superdesign-skill` | MIT | `SKILL.md` + references, driven by the hosted canvas/CLI | **OPTIONAL** (reference only; needs a hosted service) |

Alternatives seen during research (`dragoon0x/taste-skills`,
`theclaymethod/unslop`, `heydamir/unslop`, `Vijay00891/frontend-ai-skill`,
`podo/design-agent-skills`) were not adopted: they are forks, subsets or
wrappers of the same guidance, so they add no new capability.

### Why this classification

- The four ADOPT/ADAPT skills deliver their value as Markdown instructions; they
  need no runtime, which fits a 6 GB Snapdragon 732G device and offline use.
- Impeccable's engine is a Rust binary plus hooks: building it on-device costs
  far more than it returns, so only its rubric is used.
- Superdesign's core loop is a hosted canvas; ASH stays local-first, so its
  guidance is kept as reference notes only.
- Nothing is installed automatically: skills are load-on-demand definitions in
  `shared/skills/skills_index.json`.

## 2. What was implemented

`core/design_intel/` is a dependency-free, offline design-review engine:

- `rules.py` - 17 rules attributed to Hallmark (6), Impeccable (4), Unslop (6)
  and the ASH Liquid Glass system (1: an opaque background under
  `backdrop-filter` defeats the translucency the effect exists for).
- `lint.py` - deterministic HTML/CSS scanners, per-finding evidence
  (`path:line`, snippet, source), a 0-100 score and an A-F grade. HTML stack
  depth uses O(1) counters, CSS constructs are bounded (keyframes 8192 chars,
  gradients 4096 chars, `100vw` declaration lookahead 256 chars, rule blocks
  4096 chars), and directory iteration is lazy so `max_files` stops the walk
  without materialising the whole tree.
- `__main__.py` - CLI with `--json`, `--min-severity`, `--max-files`,
  `--strict` and `--rules`.

It never executes scanned code, never fetches anything and writes nothing, so it
is safe on untrusted files. Files are capped at 512 KB and 200 files by default
to bound memory on constrained devices; `lint_text` rejects oversized input.
Directory walks are deterministic (sorted per directory) and do not follow
directory symlinks, so a link cycle cannot hang older Pythons. When the count cap
stops a scan, the report (JSON and human CLI) sets `truncated: true` and prints a
note. `total_findings` records all findings before `--min-severity` filtering,
and the score/grade are computed over that full set so filtering cannot inflate
the grade. Scan flags are local to each scan (no module-global state).

Checks include: `transition: all`, layout-property animation, missing
`prefers-reduced-motion`, `overflow-x: hidden`, `100vw`, reflexive purple-blue
gradients, emoji icons, missing image alt text, unlabeled form controls (a bare
`id` is not an accessible name; `<label for>`, ARIA or `title` is required,
while hidden inputs are exempt), click handlers on non-interactive elements,
missing `lang`, skipped heading levels, nested cards, placeholder assets,
missing `:focus-visible`, undersized body type, and opaque glass backgrounds.

### Usage

```bash
python -m core.design_intel frontend          # human report
python -m core.design_intel frontend --json   # machine report
python -m core.design_intel frontend --strict # exit 1 on any error finding
python -m core.design_intel --rules           # rule catalogue with sources
```

First run on ASH's own frontend: 94/100 (A), 2 warnings - both intentional
JS-driven layout animations (voice waveform height, progress-bar width) kept as
documented warnings rather than silently waived. The linter's one fixable
finding, a `transition: all` in `frontend/css/components.css`, was fixed.

Resource safety: adversarial inputs approaching the 512 KB cap (nested tags,
unterminated keyframes/gradients/declarations, malformed markup) are linear in
file size and scanned in a few seconds at most on this device (regression tests
assert generous 10-15 s ceilings for slow phones), where the first
implementation was quadratic and could take minutes.

## 3. Skill library additions

`shared/skills/skills_index.json` now defines `design-taste` (2.6.0),
`design-direction` (2.0.0), `design-critique` (4.13.20), `design-unslop`
(unversioned upstream) and `design-canvas` (0.6.0), each with repository,
license, source path, per-client native format and `load_on_demand: true`.
`tests/agent_compatibility/test_skills.py` asserts them and that no secret
material is present.

## 4. TITAN self-improvement mapping

| Capability | Effect on TITAN |
|---|---|
| Deterministic design lint | Fast evidence-based UI review without a model call; catches regressions before SAGE. |
| Attribution per rule | Findings cite their source guidance, improving research accuracy and report quality. |
| Bounded scanning | Caps files/size, keeping context and memory use predictable on-device. |
| Skill definitions | Reusable by any harness (OpenCode, Codex, Claude Code, ASH) without duplication. |

Capabilities that need a Rust toolchain, Node scripts or a hosted canvas stay
outside TITAN's runtime and are listed as optional references.

## 5. Security and compatibility

- No new runtime dependency; Python >= 3.10 standard library only.
- No network access, no subprocess, no writes.
- Android/Termux compatible (pure Python, bounded memory).
- Licenses: MIT and Apache-2.0 guidance only; no GPL code incorporated.
- Existing behaviour preserved; the only UI change is a narrower CSS transition.

## 6. Limitations

- Textual rules are heuristics: they cannot judge taste, hierarchy or whether a
  gradient is earned; findings are advisory. Accessibility checks are partial
  (e.g. `click-without-role` covers only `div`/`span`, `reflexive-gradient` only
  hex colours, and `<label for>` is matched by id rather than full accname).
- Bounded CSS scans skip constructs whose body exceeds the per-construct
  limits; directory order is sorted and deterministic.
- Visual checks (contrast ratios, rendered layout) are out of scope for the
  offline linter; Impeccable's browser workflow covers those when available.
- `design-unslop` has no version in its upstream repository, so its `version`
  field is `unversioned` rather than invented; `design-canvas` reflects the
  verified upstream `0.6.0`.
- Superdesign and Impeccable's engine are not usable on-device without hosted
  services or a Rust build.

## 7. Rollback

Delete `core/design_intel/`, `tests/test_design_intel.py` and
`docs/DESIGN_INTELLIGENCE.md`; revert the five entries at the end of
`shared/skills/skills_index.json` (and its `updated` date), the assertion block
in `tests/agent_compatibility/test_skills.py`, and the
`frontend/css/components.css` transition line. No state or data migration is
involved.
