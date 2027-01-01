---
type: Decision Record
title: AGENTS.md for vendor neutrality
description: Agent rules live in AGENTS.md so any coding agent can use them; CLAUDE.md only imports AGENTS.md.
tags: [decision, agents, vendor-neutral]
generated: { by: claude-code/2.1.310, at: 2026-10-24T19:26:02Z }
---

# Status

Accepted (2026-10-24).

# Context

Different coding agents read different instruction files. Keeping the
rules in a vendor-specific file would lock the repositories to one agent
or require duplicated, drifting copies.

# Decision

- All rules live in `AGENTS.md`, a plain markdown file that most agents
  read.
- `CLAUDE.md` contains only `@AGENTS.md`, which Claude Code resolves as
  an import.
- Repositories start their `AGENTS.md` with
  `@../phosh-toolkit/agents/core.md`, GTK apps also with
  `@../phosh-toolkit/agents/gtk-app.md` (see [toolkit usage](../toolkit-usage.md),
  [lean agent rules](lean-agent-rules.md)).
- `setup.sh` and the scripts make no assumptions about a particular
  agent or cloud environment, with one exception since 2027-01-01:
  `setup.sh` also writes Claude Code's user memory file, because the
  project-level import alone left sessions without the rules
  ([loading the agent rules](../agent-rules-loading.md)). The user memory
  holds for **every** Claude Code project of this user, also one that is
  not of nexumia-de; the block therefore says where the rules apply
  (nexumia-de repositories and those whose `AGENTS.md` imports them) and
  to ignore them elsewhere. It sets no precedence between rules
  ([open question](owner-chat-sessions.md#open-question)). `SKIP_CLAUDE_MEMORY=1` keeps
  `setup.sh` from writing it (a block already there stays; delete it by
  hand). Considered instead: a line in every repository (the same external
  import, or a copy of the rules that drifts); a SessionStart hook per
  repository (not run in sessions with several repositories); an approval
  of external imports per project (a dialog no cloud session shows);
  importing `gtk-app.md` too (GTK rules in every repository).

# Consequences

- Switching or mixing agents needs no changes to the rules.
- Agents without import support must follow the referenced path
  themselves; the prose in each `AGENTS.md` says so.
