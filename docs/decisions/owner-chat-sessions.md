---
type: Decision Record
title: Owner chat sessions delegate, review and release
description: In a session the owner writes in directly, the main agent makes a small change itself and delegates every other one to an Opus subagent at max effort; a fresh one reviews either, and the session merges and releases the change as a new version. Tasks from the firm do none of this.
tags: [decision, agents, subagents, pull-requests, release]
generated: { by: claude-code/2.1.358, at: 2026-12-28T19:56:00Z }
sources:
  - id: github-merge
    resource: https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request
    title: GitHub Docs, REST API, merge a pull request (read in the docs' source, github/docs src/rest/data/fpt-2022-11-28/pulls.json, 2026-12-28)
---

# Status

Accepted (2026-12-28, at the owner's request).

Changed 2027-01-01, at the owner's request: a small change (at most
three files; nothing of stored data, sync, credentials, workflows or
releases) is made by the main agent itself instead of a builder; the
fresh reviewer before the push stays. Points 1 and 2 below hold for
every other change, and whoever made a change fixes what its reviewer
finds. Reason: two Opus runs at max effort for a one-line
fix cost more of the weekly limit than the main agent's short context
saves.

# Context

The owner sometimes writes with an agent directly instead of leaving an
issue to the firm. Such a session followed the rules for every session:
it did the work in its own context, used subagents only for parallel
work and on a small model, and stopped at an open, green pull request.
Review, merge and release came later, from the firm
([agents merge](agents-merge.md)).

From a chat the owner wants more: Opus at max effort for the work and
for a second look before anything is pushed, a main agent whose context
stays short, and at the end the finished feature as a new version.

# Decision

In a session the owner writes in directly:

1. The main agent only delegates and keeps its own context as short as
   possible.
2. A builder subagent (Opus, max effort) makes the change, runs the
   checks and commits. It does not push.
3. A fresh reviewer subagent (Opus, max effort) that did not write the
   change reviews it. If it is OK, the change is pushed. If not, a
   builder fixes it and a new reviewer starts, until one says OK.
4. The session then ships the change itself: pull request, required
   checks green, squash merge, release as a new version. Never with
   `--admin` or another ruleset bypass.

A task from the firm does none of this: its text says how it ends. Every
other session still stops at an open, green pull request, unless the
owner's task itself says "merge", and leaves the rest to the firm.

# Details

Worked out by the agent that wrote this record, not asked of the owner:

- **Which sessions.** The owner typed the task into the session. One
  started by the firm, a schedule or another automation is not an owner
  chat session. The GitHub account does not tell them apart: both act as
  `identical7` (checked 2026-12-28).
- **Short context.** The builder gets the owner's words, the repository
  and the branch; the reviewer gets the same words and the commits, not
  the builder's reasoning. Both answer in a few lines: what changed or
  what is wrong, the result of the checks, the commit, open doubts. The
  main agent reads neither code nor logs; besides delegating it runs the
  few commands between the runs (push, pull request, merge, start of the
  release). A question that changes nothing needs no builder and no
  reviewer.
- **Review.** It covers what the firm's review covers: logic, tests,
  running the code, screenshots for UI. It is the review by another run
  that every merge needs. After a fix the new reviewer looks at the
  whole change, not only at the fix.
- **After the push** the same holds for a red check, a conflict or a
  finding. Only bringing the branch up to date with `main` without a
  conflict needs no new review.
- **Merge.** Right before it the session looks itself whether the head
  has what `.github/rulesets/main.json` asks for: every check named there
  is green and, where `strict_required_status_checks_policy` is `true`
  (not in nuntius), the head contains the current `main`. GitHub does not
  enforce the file everywhere: on 2026-12-28 Semita's `main` had no live
  ruleset (nexumia-de/semita#23) and the toolkit's did not require `lib`
  yet ([owner checks](../owner-checks.md)). The head contains `main` when
  this prints `0`; otherwise the session brings the branch up to date and
  waits for the checks again:

  ```sh
  gh api repos/nexumia-de/<repo>/compare/main...<head> -q .behind_by
  ```

  `gh pr merge` needs GitHub's GraphQL API, which cloud sessions cannot
  reach (403). The REST call works without it; with the reviewed and
  checked head as `sha` it fails when somebody pushed in
  between:[^github-merge]

  ```sh
  gh api -X PUT repos/nexumia-de/<repo>/pulls/<n>/merge -f merge_method=squash -f sha=<head>
  ```

  It leaves the branch; where GitHub does not delete merged branches
  itself (Semita), the session does.
- **The firm** still picks up every open pull request, these included;
  its dispatcher is set up outside these repositories. Its first comment
  came 8 to 50 minutes after the opening (#266, #268, #160), the checks
  of the toolkit and Semita take 3 to 7, so a chat session is usually
  done before. Whoever is first finishes: once another run's commits or
  comments are there, the session neither pushes nor merges, lets the
  firm finish and then releases all the same. A review by the firm that
  has left no trace yet is no reason to wait: the change has had its
  review, and the firm's run finds it merged.
- **Release of an app.** The session starts the workflow *Release* by
  hand ([release pull request](../releases.md#release-pull-request)). An
  open release pull request is updated only while the version stays the
  same; when a feature raises it (0.1.1 to 0.2.0), a second one opens
  with everything from the older one in it, and the session closes the
  older one. A reviewer subagent looks at the text and the screenshots,
  then the session merges the release like any other pull request. Done
  when the tag's Flatpak run is green: it publishes the version, and
  phosh-apps passes it on to the phone
  ([app repository](../app-repository.md)).
- **Release of the toolkit.** A tag
  ([*Tag release*](../toolkit-usage.md#3c-shared-python-package)) when
  something apps pin changed: `lib/`, `flatpak/`, workflows, scripts.
  The app that needs it follows with its own pull request and release.
  Rules and docs hold from `main` at once.
- **Nothing to release.** A change users do not notice (docs, tests,
  label `no-changelog`) ends with the merge.
- **A repository's own rules** stay: merge commits for upstream merges,
  the owner's approval of each publish in aports, how quest-arc and
  tabularium set their version ([agents merge](agents-merge.md)). Who
  releases is not one of them: the owner asked for this in all their
  apps, so an owner chat session tags the release in quest-arc and
  tabularium too, although the `AGENTS.md` of both still leaves that to
  the firm alone.

# Alternatives

- **Stop at the green pull request**, as before: the owner waits for the
  firm after a change they have just talked about.
- **A label that keeps the firm away** from these pull requests: would
  save a second review, but the dispatcher has to know the label first.
  Can be added when double reviews cost too much.

# Consequences

- A change costs at least two Opus runs at max effort, every failed
  review two more, a release one more. That uses the weekly limit faster
  than a small model ([lean agent rules](lean-agent-rules.md)); what the
  main agent's short context saves is not measured.
- The reviewer subagent decides what ships. A wrong version is undone
  with a revert pull request and another release.
- Stable versions come out whenever a chat finishes a change, not only
  with the weekly run, and each contains everything merged since the
  last one.
- Repositories that do not import `agents/core.md` (LocalGameGalaxy,
  art_standalone, bionic_translation;
  [log entries](log-entries-as-files.md)) do not get the rule from their
  own files. Since 2027-01-01 a user memory that
  [loads the rules](../agent-rules-loading.md) brings it to the
  nexumia-de ones too ([open question](#open-question)).
- "Only the firm … tags releases" in the `AGENTS.md` of quest-arc and
  tabularium (section "Releases", read 2026-12-28) contradicts this
  record. Each file needs the change in its own pull request; the session
  that wrote this record could not write to those repositories, so an
  issue is needed in each.

# Open question

For the owner, not decided. This record says an owner chat session
squash merges, and since 2027-01-01 it also reaches repositories whose
own `AGENTS.md` says "merge commit, never squash":
android_translation_layer for its own pull requests, art_standalone and
bionic_translation for the pull request that brings in upstream (which
"A repository's own rules stay" above already covers). Options:

- A repository's own merge method wins over "squash merge" here; who
  merges and releases stays as above.
- "Squash merge" holds in owner chat sessions there too, and those
  `AGENTS.md` files say so or get an exception.

[^github-merge]: GitHub Docs, REST API, merge a pull request
