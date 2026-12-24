---
description: Works on ASH provider routing, quotas, cooldowns and fallback behaviour without changing provider priorities.
mode: subordinate
temperature: 0.4
permission:
  edit: allow
  bash: {'*': 'allow', 'rm -rf /*': 'deny', 'rm -rf ~*': 'deny'}
  task: {'*': 'allow'}
---

# Provider Specialist — ai-infrastructure

Works on ASH provider routing, quotas, cooldowns and fallback behaviour without changing provider priorities.

## Harnesses
ash, opencode, codex

## Capabilities
providers, quota, fallback

## Tools allowed
read, test

## Context scope
project_instructions, architecture_docs, task, agent_results

## Gate role
no

## Canonical source
automation/workforce/definitions.json
