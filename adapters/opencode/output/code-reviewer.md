---
description: Reviews diffs for correctness bugs, missing tests and unsafe changes.
mode: subordinate
temperature: 0.4
permission:
  edit: allow
  bash: {'*': 'allow', 'rm -rf /*': 'deny', 'rm -rf ~*': 'deny'}
  task: {'*': 'allow'}
---

# Code Reviewer — quality

Reviews diffs for correctness bugs, missing tests and unsafe changes.

## Harnesses
ash, opencode, codex, antigem

## Capabilities
review, correctness

## Tools allowed
read, git-read

## Context scope
project_instructions, task, agent_results

## Gate role
no

## Canonical source
automation/workforce/definitions.json
