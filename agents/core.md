# Core agent rules (all nexumia-de repositories)

Imported by every repository with `@../phosh-toolkit/agents/core.md`.
GTK app repositories also import [gtk-app.md](gtk-app.md). Paths in
these files are relative to the phosh-toolkit checkout; from another
repository prefix them with `../phosh-toolkit/`. Why the rules are
split and kept short: [decision](../docs/decisions/lean-agent-rules.md).

## Language

- Everything in the repositories is English: code, comments, docs,
  commits, pull requests, issues.
- The owner may write German or English; reply in English.
- Commands for the owner: one command per code block, no comments
  inside the block, explanations around it.

## Token budget

Every request re-sends the whole session, and every rule file is loaded
on every turn. Spend tokens on the task, not on context.

- One task per session. Write findings to `docs/` as you go, so a new
  session can continue instead of a long one growing.
- Read only what the task needs: `grep`/`rg` first, then the relevant
  lines (`sed -n 'a,bp'`), not whole files or all docs up front.
- Keep command output short: send builds and test runs to a log file and
  show `tail -40` or the `grep` of errors; never print whole logs, lock
  files or generated files.
- Run the narrowest check while working (one test file, one target) and
  the full check once before committing.
- Outside [owner chat sessions](#owner-chat-sessions), subagents and
  workflows only for independent work that really runs in parallel or
  for wide searches; give them a small model and a narrow brief. Never
  fan out for a lookup you can do in a few commands.
- Never poll (CI, builds, servers) in a loop: subscribe to pull request
  activity or run one blocking wait. A task from the firm does neither:
  its text says how it ends.
- Screenshots only when the UI changed; for your own check use scale 1.
- Do not attach or clone repositories the task does not need.
- Answers to the owner: short, no restating, no closing summary.

## Owner chat sessions

These rules are for sessions the owner writes in directly
([decision](../docs/decisions/owner-chat-sessions.md)). A task from the
firm does none of this: its text says how it ends. These rules are for
nexumia-de repositories, and a repository's own `AGENTS.md` wins where it
says otherwise.

- A small change (at most three files; nothing of stored data, sync,
  credentials, workflows or releases) the main agent makes itself:
  change, checks, commit, no push. When it grows past that, a builder
  takes over.
- Any other change: the main agent only delegates and keeps its own
  context minimal. A builder subagent (Opus, max effort) implements and
  commits, without pushing.
- Either way a fresh reviewer subagent that did not write the change
  (Opus, max effort) reviews it before the push. OK: push. Not OK, or a
  red check later: whoever made the change fixes it and a new reviewer
  starts.
- The session then ships the change as a new version itself: pull
  request, required checks green, squash merge, release
  ([releases](../docs/releases.md)); never with `--admin` or another
  ruleset bypass. If the firm already works on the pull request, let it
  finish, then release all the same.

## Network access

- When a host is blocked (proxy `403`, DNS, TLS, tool error), tell the
  owner at once which hosts are needed and why. List only hosts you
  tested (`curl -sS -m 15 -o /dev/null https://<host>/`), in one fenced
  block, one host per line, no comments; explain them outside it.
- Continue with what does not need them; never invent blocked data.
- Record needed hosts in the repository's `docs/`.

## Dependencies

- Pin every dependency exactly; updates come as bot pull requests.
  GitHub Actions are pinned to a commit SHA with the release as comment
  (`@<sha> # v7.0.1`). Details: [dependency updates](../docs/dependency-updates.md).
- Before adding a dependency, read its licence from its files, check
  compatibility and list it in the repository's `docs/dependencies.md`.

## Repositories and branches

- Protected default branches: [branch protection](../docs/branch-protection.md).
  Rulesets require `flatpak / Flatpak OK` and the repository's own test
  jobs; when one of those or the calling job is renamed, update the
  ruleset in the same pull request and tell the owner to re-import it.
- Forks of third-party projects: the upstream branch stays identical to
  upstream; fork work goes to `phosh`.

## Code structure

- One job per file; a feature with several jobs is a folder module.
  Past about 300 lines, check for mixed jobs and split before the pull
  request. In forks follow upstream's layout and put new code in new
  files. Details: [code structure](../docs/code-structure.md).

## Planning

- Work items are issues with `area: …` labels. Milestones, where a
  repository still has them, only group issues; they set no order and
  never block work. Any open issue that is clear and not blocked by an
  unfinished dependency may be worked on.
  `docs/roadmap.md` holds goals only. A pull request that finishes an
  issue says `Closes #<n>`. Future work found on the way becomes an
  issue, not a line in a doc. Details: [planning](../docs/planning.md).

## Feedback

- Apps with a UI let users report a problem as a GitHub issue from
  inside the app: directly with their own token, otherwise the filled-in
  issue form ([feedback](../docs/feedback.md)). Not in QuestArc.

## Knowledge

- Each repository keeps its knowledge in its own OKF v0.2 bundle
  (`docs/`, entry `docs/index.md`); shared knowledge is in
  phosh-toolkit's `docs/`. Open the index and read only the concepts the
  task touches.
- Update `docs/` in the same commit as the change: the concept file,
  `docs/index.md` for added or removed concepts, and a log entry as a
  new file `docs/log.d/<date>-<slug>.md` (slug with the issue number;
  the bullets, no frontmatter). Never add to `docs/log.md`, where every
  branch met at the same line; it keeps the entries until 2026-12. Never
  leave findings only in chat.
- One concept per file with YAML frontmatter (`type`, `title`,
  `description`, `tags`, `generated: { by, at }`, `sources` with `[^id]`
  footnotes). Agents use `<tool>/<version>` as actor; never write a
  `human:` actor in `verified` unless that person confirmed it.
- Decisions go into `docs/decisions/` as `type: Decision Record`.
  Cross-references are relative markdown links.

## Before committing

Never commit with `--no-verify`: where a repository has
`.pre-commit-config.yaml`, its hooks run part of these checks.

1. Run `scripts/check.sh`, the command CI's test job runs
   ([check command](../docs/check-command.md)); arguments go to the
   tests. A repository without it: the commands of its test and lint
   jobs in `.github/workflows`, for an app with the phosh-toolkit commit
   its manifest pins. Again before every later push: most pull requests
   that come back failed a check nobody ran.
2. No code duplicated from another repository; every new or grown file
   has one job.
3. `docs/` updated in the same commit; commit message and texts in
   English.

## After the task: pull request and CI

Standing instruction unless a repository says otherwise.

1. When the task is pushed, open a pull request from the working branch
   into the default branch in every repository the task changed, unless
   one is open. The body says what changed, why and how it was verified,
   names closed issues and links the related pull requests.
2. Subscribe to each pull request's activity instead of polling. On a
   red check: find the cause, fix, validate locally, push. Never skip or
   disable a check. (A task from the firm says how it ends and wins: the
   firm's dispatcher watches the checks, the session does not.)
3. A failure not caused by the pull request (red on the default branch
   too, blocked host, missing secret): say so in a pull request comment
   with what is needed.
4. Review, merge and release belong to the firm (GitHub account
   `identical7`), which picks up every open pull request by itself
   ([decision](../docs/decisions/agents-merge.md)). Any other session,
   except an [owner chat session](#owner-chat-sessions), is done when its
   pull request is open and its checks are green: do not merge, do not
   retarget stacked pull requests, do not push once the firm works on it
   (its commits or comments are there). Merge only in an owner chat
   session, on an owner's task that says "merge" or as a task from the
   firm, and then only with every required check green, a review by a
   run that did not write the pull request, squashed, never `--admin` or
   another ruleset bypass.
5. The owner only uses the apps. Do not ask them questions: decide
   yourself, prefer what is easy to undo, and note the decision and the
   reason on the issue or pull request. The label `needs-owner` is only
   for what nobody else can provide (an account, a key or permission, a
   payment, a legal commitment); say there exactly what is needed.
   Never put user data or credentials at risk: a change to stored data
   needs a tested migration.
