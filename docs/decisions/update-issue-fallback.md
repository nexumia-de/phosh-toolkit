---
type: Decision Record
title: An issue where GitHub Actions may not open the update pull request
description: The weekly update check asks for the pull request in an issue when the repository does not let GitHub Actions open one, instead of failing.
tags: [decision, dependencies, updates, ci]
generated: { by: claude-code/2.1.357, at: 2026-12-23T05:30:00Z }
---

# Status

Accepted (2026-12-23, nexumia-de/phosh-toolkit#154).

# Context

A repository setting that only an admin can change decides whether
`GITHUB_TOKEN` may open pull requests. It is off in phosh-toolkit and
cirro. There the weekly run pushed the update branch, failed at the pull
request and told nobody: libshumate 1.7.1, which fixed a bug users saw
(nexumia-de/phosh-toolkit#144), waited a month.

# Decision

When GitHub refuses exactly for that reason, `scripts/publish-update.sh`
opens an issue that names the branch. Issues are read and worked on in
every repository, and `GITHUB_TOKEN` may always open them: the callers
already grant `issues: write` for the runtime issue.

Not chosen:

- waiting for an admin to change the setting: every new repository starts
  with it off, so the same silent failure would come back;
- leaving the run red as well: the update is handed over, and a weekly
  red run hides real failures.

# Consequences

- The setting and `UPDATE_TOKEN` are conveniences, no longer required.
- A pull request opened from the issue starts CI, which one opened with
  `GITHUB_TOKEN` does not.
- Update branches of superseded runs stay until somebody deletes them.
- Apps get this with the toolkit tag their workflow pins.
