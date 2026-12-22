---
type: Decision Record
title: Milestones do not gate work
description: Agents work on any clear, unblocked issue regardless of its milestone; milestones only group issues, bug and design issues come first.
tags: [decision, planning, milestones, agents]
generated: { by: claude-code/2.1, at: 2026-12-04T19:30:00Z }
sources:
  - id: pr85
    title: "Planning: milestones no longer gate work (nexumia-de/phosh-toolkit#85, opened by the owner)"
    url: https://github.com/nexumia-de/phosh-toolkit/pull/85
---

# Status

Accepted (2026-12-04, at the owner's request[^pr85]). Replaces the rule "work on
the lowest open milestone" from [planning in GitHub issues](planning-issues.md).

# Context

The rule "work on the lowest open milestone and do not start a later one
without asking" made the agent firm stop whenever the lowest milestone
waited for the owner: between 2026-11-29 and 2026-12-04, 33 of its runs
(mirage, taberna) only commented that the issue belongs to a later
milestone and labelled it `needs-owner`. The owner had to answer
questions that were no questions, and finished nothing faster.

# Decision

Milestones no longer set an order. Any open issue that is clear and whose
dependencies (`Depends on #n`) are done may be worked on. Order: `bug` and
`design` issues first, then the oldest. Milestones may stay as a grouping
or be dropped; new issues do not need one.

# Consequences

- Later features can land before earlier ones; dependencies are named
  explicitly in the issue instead of implied by the milestone.
- `needs-owner` is only for real decisions (since 2026-12-22 only for
  what the owner alone can provide, [decision](agents-merge.md)).

[^pr85]: Planning: milestones no longer gate work, nexumia-de/phosh-toolkit#85
