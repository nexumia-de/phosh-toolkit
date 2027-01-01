---
okf_version: "0.2"
---

# Phosh toolkit knowledge bundle

This directory is an [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md)
(OKF v0.2) bundle. One file per concept, YAML frontmatter, plain markdown
links between concepts. Change history: one file per entry in
[log.d/](log.d/), entries until 2026-12-22 in [log.md](log.md).

# Target platform

* [Device](device.md) - The phone the apps are developed for: Fairphone 6, Phosh 0.59 on postmarketOS, 1116×2484 at scale 3.
* [Phosh](phosh.md) - The GNOME-based mobile shell the apps run under.

# Guidelines

* [Adaptive libadwaita UI](adaptive-libadwaita.md) - How to build GTK4/libadwaita UIs that work at 360×720 and on the desktop: navigation and swipe back, thumb reach (controls at the bottom), touch targets and gestures.
* [Visual design](design.md) - Stock libadwaita styling, colour, typography, icons, text and feedback patterns (undo instead of confirmation), with a review checklist.
* [Report a problem from the app](feedback.md) - Every app's "Report a Problem…": a GitHub issue with the user's own token, otherwise the filled-in issue form in the browser; what is sent, `phosh_toolkit.feedback`.
* [App metadata](app-metadata.md) - App id, names, `.desktop` file, metainfo, support link and Report a Problem menu, with the validators to run.
* [Support for development](support.md) - Voluntary support through Liberapay (Open Collective later): link in metainfo, About dialog, README and FUNDING.yml; wording, donor privacy, fees.
* [Screenshot testing](screenshot-testing.md) - How scripts/screenshot.sh renders an app at phone size and its Broadway quirks.

# Workflows

* [Host setup](host-setup.md) - What setup.sh installs (full and ci profiles), why cage replaced weston, and the apt hardening.
* [Owner checks](owner-checks.md) - What only the owner can do after the issue clean-up of 2026-11-22: settings, accounts, tags, device and CI observations.
* [Planning with issues and milestones](planning.md) - Issues are the work items, milestones only group them (no order), labels classify; roadmap.md keeps the goals; an optional organisation Project shows all repositories.
* [Releases, changelog and screenshots](releases.md) - Changelog fragments, release pull request, automatic tag, release notes from the metainfo and screenshots taken by CI from the built Flatpak.
* [Flathub readiness](flathub.md) - What is prepared for a later Flathub submission, what still blocks it, and the submission steps.
* [Flatpak build and install](flatpak-workflow.md) - Build Flatpak bundles locally and in CI, publish the stable (tags) and nightly (main) channels, and install them on the phone.
* [Roll back an app](rollback.md) - How the owner goes back to an app's previous version: taking the bad release out of the repository and installing again, or the bundle of the previous release.
* [Shared app repository](app-repository.md) - Publish all apps as one Flatpak repository that GNOME Software on the phone installs and updates from.
* [Dependency updates](dependency-updates.md) - Pinned versions kept current by the update-check workflow (Flatpak modules, GNOME runtime) and Dependabot (GitHub Actions).
* [One check command](check-command.md) - `scripts/check.sh` in every repository runs the test and lint steps CI runs, for apps with the pinned toolkit commit; how an app adopts it.
* [Consumer check](consumer-check.md) - `scripts/check-consumers.sh` runs the checks of the apps that use the toolkit against a toolkit checkout before the change is tagged; the informational CI job and how to make it required.
* [Tests in the shipped runtime](runtime-tests.md) - `scripts/test-in-runtime.sh` and the workflow input `runtime-tests` run an app's pytest suite inside its built Flatpak, on the library versions users get, with `--toolkit` against a toolkit checkout; results per app.
* [Installing apt packages in CI](ci-apt-install.md) - One script and composite action for apt installs with lock timeout and retries, used by all workflows.
* [Licensing](licensing.md) - REUSE for own files, licence inventory, licence texts and source bundles for bundled code, data attribution.
* [Branch protection](branch-protection.md) - Ruleset files that keep main behind pull requests with green CI and release tags fixed, and how to import them.
* [Toolkit usage](toolkit-usage.md) - How an app repository consumes this toolkit.
* [Loading the agent rules](agent-rules-loading.md) - Why the `@../phosh-toolkit` import can load nothing, the setup script lines for cloud environments, the user memory block and the session self-check.
* [Code structure](code-structure.md) - One job per file, folder modules for features with several jobs, the project's own layout, when to split.

# Shared code

* [Shared connection and playback](shared-connection.md) - The `phosh_toolkit` Python package: HTTP with client certificates, home/local and remote route with server id check, keyring, connection form, media proxy and playbin player, image cache, own location, release notes for the About dialog and What's New after an update.
* [Translations of the toolkit's texts](translations.md) - `i18n.use()` shows What's New, Report a Problem and the Style row in the app's language (German so far); English by default.
* [Closed pages are freed](closed-pages.md) - Why an app's closed pages, dialogs and windows stay in memory, how `closing.Closer` frees them, what late answers must ask, and what was measured per app.
* [Place search and switchable services](place-search.md) - Nominatim search and place names within the usage policy, the search dialog, and the switch file that moves or pauses a service without a release.
* [Downloads for offline use](downloads.md) - The download engine Nauta and Ephyra share: saved queue, resumable files written atomically, room accounting, cancel, retry, network condition; the app opens the requests.
* [Folders the user chooses](folders.md) - The folder list preferences group, the single folder row and the download folder outside the app: file chooser portal, saved paths, missing folders, `safe_name()`, blocked kind `folder`.
* [Uploads to the media server](uploads.md) - The upload engine Nauta and Ephyra share: a WebDAV folder beside the server, saved queue, one worker, never replacing a file; the "Uploads" form part and the server setup.
* [Dependencies of the shared Flatpak modules](dependencies.md) - libshumate and protobuf-c in `flatpak/`, with version, licence and how they are kept current.
* [Security review of phosh_toolkit](security-review.md) - Findings of the 2026-11 review of the shared package with severity, fix and test, what was decided without a change and what apps adopt with the pin bump.

# Decision records

* [Decisions](decisions/index.md) - Why the toolkit and the app repositories are set up the way they are.
