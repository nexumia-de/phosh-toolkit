---
type: Decision Record
title: Agents merge reviewed pull requests
description: The firm (identical7) reviews pull requests and merges them once the required checks are green; other sessions stop at an open, green pull request, except owner chat sessions, which merge and release their own; the owner acts as the customer and is asked only for what they alone can provide.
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
- Release pull requests (branch `release/v<version>`, title "Release
  <version>") stay with the owner, because publishing is the customer's
  decision.
- Questions for the owner go to the issue or pull request, with the label
  `needs-owner`.

# Update 2026-12-22: only the firm reviews and merges

"Another agent reviews and merges it" did not say which one. Sessions the
owner had started themselves took it as their job, asked the owner for a
merge and did so while the firm was still reviewing the same pull request
(nauta#133). Now the firm (GitHub account `identical7`) is the only one
that reviews and merges; every other session ends with an open pull
request and green checks, unless the owner's task itself says "merge".
Inside the firm the rule above stays: the run that wrote a pull request
does not review or merge it.

The same day the owner decided that nothing waits for them any more: they
only want to use the apps, are their only user, and accept that something
breaks now and then. So the firm also merges sensitive changes and release
pull requests, and agents answer product questions themselves.
`needs-owner` is left for what only the owner has: an account, a key or
permission, a payment, a legal commitment. This replaces the last two
points of the decision above. Pull requests by strangers still need the
label `approved`.

What follows from it, worked out by the firm in the review of the pull
request, not asked of the owner:

- Toolkit releases are tagged by the firm (workflow *Tag release*).
- Names of apps are picked by the agent, with the alternatives on the
  issue ([app names](app-names.md)); the owner can still change one.
- A repository whose own `AGENTS.md` says the owner tags releases keeps
  that rule until it is changed there. quest-arc and tabularium had such a
  rule; since nexumia-de/quest-arc#241 and nexumia-de/tabularium#15 the
  firm tags their releases too: first the pull request that sets the
  manifest's version, then the tag on its merge commit.
- Rules in other repositories that still left merges to the owner
  (nuntius, art_standalone, bionic_translation, aports, quest-arc's
  journeys) name the firm since 2026-12-23
  (nexumia-de/phosh-toolkit#156). Unchanged there: merge commits for
  upstream merges, nothing goes upstream on an agent's initiative, and
  the owner's approval of each publish in aports.

# Update 2026-12-28: owner chat sessions merge their own

A session the owner writes in directly no longer stops at the open pull
request. A fresh subagent that did not write the change has reviewed it
before the push; the session then merges its pull request and the
release itself, under the conditions above: required checks green,
squashed, no bypass. When the firm is already working on the pull
request, the firm finishes it, and the session then releases all the
same. Why and how: [owner chat sessions](owner-chat-sessions.md). For
the firm and every other session nothing changes.

# Consequences

Work reaches `main` without waiting for the owner. The second-agent
review replaces the owner's look at the diff, so its quality decides what
ships; a wrong merge is undone with a revert pull request.

[^rulesets]: nexumia-de rulesets (.github/rulesets/main.json)
