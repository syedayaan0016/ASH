---
description: Selects the minimum context each agent receives and keeps shared memory scoped.
mode: subordinate
temperature: 0.4
permission:
  edit: allow
  bash: {'*': 'allow', 'rm -rf /*': 'deny', 'rm -rf ~*': 'deny'}
  task: {'*': 'allow'}
---

# Context Manager — ai-infrastructure

Selects the minimum context each agent receives and keeps shared memory scoped.

## Harnesses
ash, opencode, codex, antigem

## Capabilities
context-isolation, summarization

## Tools allowed
read

## Context scope
task, agent_results, approved_decisions

## Gate role
no

## Canonical source
automation/workforce/definitions.json
