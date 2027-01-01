---
type: Playbook
title: Loading the agent rules
description: Why a repository's @../phosh-toolkit import can load nothing, the setup script of a cloud environment that loads the core rules anyway, and the self-check.
resource: ../scripts/claude-memory.sh
tags: [agents, cloud, setup]
generated: { by: claude-code/2.1.358, at: 2027-01-01T00:00:00Z }
sources:
  - id: memory
    resource: https://code.claude.com/docs/en/memory
    title: Claude Code documentation, How Claude remembers your project, read 2027-01-01
  - id: cloud
    resource: https://code.claude.com/docs/en/cloud-environments
    title: Claude Code documentation, Cloud environments, read 2027-01-01
---

# Problem

Every repository's `AGENTS.md` starts with
`@../phosh-toolkit/agents/core.md`. That line loads nothing when:

- phosh-toolkit is not checked out beside the repository, as in a cloud
  session that did not attach it; or
- the file is there but the external imports of the project were not
  approved: an import in a project's memory file that points outside the
  working directory needs a one-time approval dialog in an interactive
  terminal, and stays off without it.[^memory]

# What loads the rules

`scripts/claude-memory.sh`, run by `setup.sh` (full profile), writes a
marked block to the user memory file `~/.claude/CLAUDE.md` that imports
this checkout's `agents/core.md` by absolute path. Imports in user memory
load without the dialog (except Cowork on the desktop),[^memory] and a
setup script that writes this file is the documented way to bring user
instructions into a cloud session.[^cloud] No repository has to change.

The block is the script's; everything else in the file is kept. Where
`CLAUDE_CONFIG_DIR` is set, the file is in that directory. The block
also says where the rules apply: in nexumia-de repositories and in any
repository whose `AGENTS.md` imports them; in any other project they are
to be ignored. It says nothing about which of two rules wins.

# GTK apps

A GTK app's own `@…/gtk-app.md` line is such a project import: it loads
nothing in a cloud session (seen with `/context`, Claude Code 2.1.358).
The block does not import `gtk-app.md`, because user memory holds for
every repository and the GTK rules would then apply to, and cost tokens
in, repositories that are no GTK app. Instead the block, which always
loads, tells the agent to read the file, named by its absolute path,
where the repository's `AGENTS.md` imports it. That is an instruction the
agent has to follow, not a loaded file; `rules-check.sh` reports it, and
the sentence in the `AGENTS.md` template repeats it.

# Setting up a cloud environment

In the environment's settings at claude.ai/code, field *Setup script*:

```sh
#!/bin/bash
[ -d phosh-toolkit ] || git clone -q https://github.com/nexumia-de/phosh-toolkit.git || true
if [ -f phosh-toolkit/setup.sh ]; then
  bash phosh-toolkit/setup.sh || true
fi
```

For an environment that needs no GTK build stack, replace the `if` block
with `bash phosh-toolkit/scripts/claude-memory.sh || true`.

The environment caches the file system the script leaves and runs it
again after a change or after about two days,[^cloud] so the rules can be
that much behind the toolkit's `main`. A running session does not get the
change.

# Self-check

At session start, from a repository:

```sh
bash ../phosh-toolkit/scripts/rules-check.sh
```

It names every file the repository needs: `core.md`, and `gtk-app.md`
where a tracked `AGENTS.md` of the repository, at any depth, imports it.
For a file the user memory does not import (with the block as written
here, `gtk-app.md` in every GTK app) it prints "read this file now" and
the absolute path. Exit status:

- `0`: every needed file is there and readable; read the ones it says to.
- `1`: a needed file is missing or not readable.

It cannot see the agent's context: without the headings "Core agent
rules" and, in a GTK app, "Agent rules for Phosh GTK apps" there, the
agent reads the files anyway. `/context` in Claude Code lists the memory
files that were loaded.
If the script itself is missing, phosh-toolkit is not there: clone it to
`../phosh-toolkit` and read `agents/core.md`.

# Not verified

Tested with a fake `HOME` (`tests/test_claude_memory.py`). Not yet seen
in a fresh cloud environment: that the clone works there without
attaching phosh-toolkit, that the checkout survives into a session
started from the cache, and that the session shows the rules. Check the
first session after setting it up with `/memory` or the self-check.
With the project's import approved as well, Claude Code 2.1.358 loads
`core.md` once.

[^memory]: Claude Code documentation, memory, "Import additional files"
[^cloud]: Claude Code documentation, cloud environments
