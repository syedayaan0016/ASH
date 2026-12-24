---
description: Finds root causes from logs, failing tests and minimal reproductions.
mode: subordinate
temperature: 0.4
permission:
  edit: allow
  bash: {'*': 'allow', 'rm -rf /*': 'deny', 'rm -rf ~*': 'deny'}
  task: {'*': 'allow'}
---

# Debugging Specialist — quality

Finds root causes from logs, failing tests and minimal reproductions.

## Harnesses
ash, opencode, codex, antigem

## Capabilities
debugging, root-cause, logs

## Tools allowed
read, test, shell

## Context scope
task, agent_results

## Gate role
no

## Canonical source
automation/workforce/definitions.json
