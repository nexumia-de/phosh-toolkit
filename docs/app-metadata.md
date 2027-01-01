---
type: Guideline
title: App metadata
description: Rules for an app's id, names, .desktop file, metainfo, support link and Report a Problem menu, and the validators to run before committing them.
tags: [metadata, desktop-file, metainfo, app-id, phosh]
generated: { by: claude-code/2.1, at: 2027-01-01T12:00:00Z }
---

# Rules

Moved here from `agents/gtk-app.md` on 2027-01-01, unchanged, so they
are read when a task touches metadata instead of on every turn
([lean agent rules](decisions/lean-agent-rules.md)).


- App id `de.nexumia.<AppName>`, files named after it
  ([decision](decisions/domain-names.md)).
- Code name for repository and app id; the visible name says what the
  app does. For a new app or renaming, pick the best name and list the
  alternatives on the issue ([decision](decisions/app-names.md)).
- `.desktop`: `X-Purism-FormFactor=Workstation;Mobile;` including the
  trailing `;` (Phosh hides the app otherwise;
  `desktop-file-validate` does not catch it, [Phosh](phosh.md)):

  ```sh
  grep -Eiq '^X-Purism-FormFactor=.*mobile;' path/to/*.desktop
  ```

- metainfo: `<recommends><display_length compare="ge">360</display_length></recommends>`
  and `<supports>` with `pointing`, `keyboard` and `touch` controls.
- Support link `https://liberapay.com/suitably`: metainfo
  `<url type="donation">`, About dialog `add_link("Support Development", …)`,
  README, `.github/FUNDING.yml`; no prompts in the main UI
  ([support](support.md)).
- Main menu **Report a Problem…** (`app.report-problem` from
  `phosh_toolkit.feedback.install`), About dialog
  `issue_url=feedback.issue_url(…)` ([feedback](feedback.md)).
- Before committing metadata, fix every error and warning of:

  ```sh
  appstreamcli validate path/to/*.metainfo.xml
  desktop-file-validate path/to/*.desktop
  ```
