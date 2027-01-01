---
type: Playbook
title: Loading the agent rules
description: Why a repository's @../phosh-toolkit import can load nothing, the setup script of a cloud environment that loads the core rules anyway, and the self-check.
resource: ../scripts/claude-memory.sh
tags: [agents, cloud, setup]
generated: { by: claude-code, at: 2027-01-01T00:00:00Z }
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
`CLAUDE_CONFIG_DIR` is set, the file is in that directory. Only
`core.md` is imported: `gtk-app.md` is for GTK apps only and still comes
through their own `AGENTS.md`.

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

It exits 0 when the user memory imports an existing `core.md`, otherwise
1 and names the file to read. It cannot see the agent's context: without
the heading "Core agent rules" there, the agent reads the file anyway. If
the script itself is missing, phosh-toolkit is not there: clone it to
`../phosh-toolkit` and read `agents/core.md`.

# Not verified

Tested with a fake `HOME` (`tests/test_claude_memory.py`). Not yet seen
in a fresh cloud environment: that the clone works there without
attaching phosh-toolkit, that the checkout survives into a session
started from the cache, and that the session shows the rules. Check the
first session after setting it up with `/memory` or the self-check.
Whether Claude Code reads the file twice when the project's import is
approved as well was not checked.

[^memory]: Claude Code documentation, memory, "Import additional files"
[^cloud]: Claude Code documentation, cloud environments
