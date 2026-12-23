---
type: Decision Record
title: Log entries are files
description: Every change adds its log entry as a file of its own in docs/log.d/, because all branches met at the top of docs/log.md and GitHub does not honour merge=union.
tags: [decision, documentation, git, agents]
generated: { by: claude-code/2.1.318, at: 2026-12-23T00:30:00Z }
sources:
  - id: discussion
    resource: https://github.com/orgs/community/discussions/9288
    title: "GitHub community: Pull request conflicts, support merge=union in .gitattributes"
  - id: kubernetes
    resource: https://github.com/kubernetes/kubernetes/pull/70576
    title: "kubernetes: remove the union merge driver since GitHub doesn't support it"
  - id: pgcolumnar
    resource: https://github.com/commandprompt/pgcolumnar/issues/1116
    title: "pgcolumnar: GitHub's merge button does not honour the CHANGELOG union driver"
---

# Status

Accepted (2026-12-23), by the agent, on issue 161. Easy to undo: the
files can be pasted into `log.md`.

# Context

Every pull request added its entry at the same line of `docs/log.md`, so
two open pull requests of one repository always conflicted and a session
had to resolve it.

# Options

- **`docs/log.md merge=union` in `.gitattributes`.** Works in a local
  merge. GitHub's merge button, conflict check and *Update branch* do not
  read the file: GitHub's support said so (quoted in the community
  discussion, open since 2021 [^discussion]), Kubernetes removed the
  attribute for that reason [^kubernetes], and another project reports
  the same for the merge button [^pgcolumnar]. Not tried in our
  own repositories: that needs test branches and a pull request in a
  public repository which a session cannot delete again.
- **One file per entry, collected into `log.md` at a release**, as
  LocalGameGalaxy does. Needs a script and a release pull request; the
  toolkit has none.
- **One file per entry, never collected.** Nothing to run; two branches
  never touch the same file.

# Decision

One file per entry, never collected: `docs/log.d/<date>-<slug>.md`, date
as `YYYY-MM-DD`, slug with the issue number where there is one. Content:
the bullets as before (`* **Fix**: …`), no frontmatter and no heading;
links are relative to `docs/log.d/`. `docs/log.md` keeps the entries
until 2026-12-22 and gets no new ones.

The rule is in `agents/core.md`, which every repository except
LocalGameGalaxy, art_standalone and bionic_translation imports from
`main`, so it holds there at once. The folder appears with the first
entry.

# Consequences

- Newest first is `ls -r docs/log.d`; searching both is
  `grep -r <word> docs/log.md docs/log.d`.
- A bundle that names only `log.md` in its index gets the folder added
  with the repository's issue for the [check command](../check-command.md).

[^discussion]: GitHub community: Pull request conflicts, support merge=union in .gitattributes
[^kubernetes]: kubernetes: remove the union merge driver since GitHub doesn't support it
[^pgcolumnar]: pgcolumnar: GitHub's merge button does not honour the CHANGELOG union driver
