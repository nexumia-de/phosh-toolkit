---
type: Decision Record
title: Agents merge reviewed pull requests
description: Agents merge pull requests once the required checks are green and a second agent reviewed them; the owner acts as the customer and is asked only through issues.
tags: [decision, agents, pull-requests]
generated: { by: claude-code/2.1, at: 2026-11-29T19:40:00Z }
sources:
  - id: rulesets
    title: nexumia-de rulesets (.github/rulesets/main.json)
    url: ../../.github/rulesets/main.json
---

# Status

Accepted (2026-11-29, at the owner's request).

# Context

Until now `agents/core.md` said "Do not merge; merging stays with the
owner". Finished work waited for the owner, who wants to act as the
customer of a software firm instead: describe what is wanted in issues,
answer questions, use the result. The rulesets already require the
repository's checks and no approving review[^rulesets], so a merge by an
agent cannot skip a required check.

# Decision

- An agent merges a pull request when every required check is green and
  a review found nothing blocking, with `gh pr merge --squash
  --delete-branch`; never `--admin` or another bypass.
- The author of a pull request does not merge it: a second agent run
  reviews it (logic, tests, running the code, screenshots for UI) and
  merges it. On Agent Canvas the "firm" automations do this
  (homelab documentation, `services/openhands.md`).
- Dependency updates from bots are merged without review once all checks
  are green.
- Release pull requests stay with the owner, because publishing is the
  customer's decision.
- Questions for the owner go to the issue or pull request, with the label
  `needs-owner`.

# Consequences

Work reaches `main` without waiting for the owner. The second-agent
review replaces the owner's look at the diff, so its quality decides what
ships; a wrong merge is undone with a revert pull request.

[^rulesets]: nexumia-de rulesets (.github/rulesets/main.json)
