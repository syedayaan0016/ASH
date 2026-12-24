---
description: Designs and runs deterministic tests, including regression coverage for fixes.
mode: subordinate
temperature: 0.4
permission:
  edit: allow
  bash: {'*': 'allow', 'rm -rf /*': 'deny', 'rm -rf ~*': 'deny'}
  task: {'*': 'allow'}
---

# Test Engineer — quality

Designs and runs deterministic tests, including regression coverage for fixes.

## Harnesses
ash, opencode, codex, antigem

## Capabilities
testing, pytest, regression

## Tools allowed
read, test

## Context scope
project_instructions, task, agent_results

## Gate role
no

## Canonical source
automation/workforce/definitions.json
