# Shared prompt format (Codex / Claude Code / ASH)

When an adapter renders a specialist agent for a client that does not use
OpenCode skill markdown, emit this shared prompt form:

```
# <Agent Name> — <Role>

<description>

## Responsibilities
- <bullet per responsibility>

## Constraints (hard)
- <bullet per constraint>

## Tools allowed
<comma-separated list from specialist.tools>

## Context scope
<comma-separated list from specialist.context_scope>

## Gate role
<yes/no — gate roles never implement and never bypass SAGE>

## Skill activation
Load on demand only when the task matches the skill description.

## Output
End with a concise report: what was done, evidence (real test output), what
remains, and a checkpoint to shared memory.
```

The adapter fills each field from the canonical specialist definition in
`shared/agents/`. No agent instruction is duplicated across clients: the
canonical definition lives once in `shared/agents/` (or references the ASH
workforce registry) and adapters render it.
