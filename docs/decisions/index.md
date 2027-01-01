# Decision records

* [Flatpak as distribution format](flatpak-distribution.md) - Apps ship as Flatpak bundles built for x86_64 and aarch64.
* [Own Flatpak repository](own-flatpak-repo.md) - All apps are published as one signed Flatpak repository on GitHub Pages.
* [Domain-based names](domain-names.md) - App ids are de.nexumia.* and the repository is served at flatpak.nexumia.de, independent of the code host.
* [Release channels from main and tags](release-channels.md) - main feeds the nightly app <app id>.Devel, tags v<version> feed the stable app; no long-lived nightly branch.
* [Release automation](release-automation.md) - Changelog fragments per pull request, a release pull request writes the metainfo <release>, merging tags; screenshots from the built Flatpak as release assets.
* [Planning in GitHub issues](planning-issues.md) - Issues, milestones and labels instead of roadmap checklists; an organisation Project is an optional view.
* [Milestones do not gate work](no-milestone-gate.md) - Agents work on any clear, unblocked issue; milestones only group, bug and design issues first.
* [CI build environment](ci-build-environment.md) - Flatpak CI stays on plain Ubuntu runners instead of Flathub's build container.
* [One repository per app](one-repo-per-app.md) - Every app lives in its own repository.
* [Central toolkit](central-toolkit.md) - Shared setup, rules, scripts and CI live in phosh-toolkit.
* [Code reuse between apps](code-reuse.md) - Rule of three; shared code moves into phosh-toolkit and apps pin it to a tag.
* [Pinned dependencies with automated updates](pinned-dependencies.md) - Exact pins; bots open update pull requests and issues; licences checked in the same CI gate.
* [Support platforms](support-platforms.md) - Liberapay now, Open Collective once hosted; one support link per app, no prompts in the main UI.
* [OKF for documentation](okf-docs.md) - Knowledge is kept as an Open Knowledge Format bundle in docs/.
* [Log entries are files](log-entries-as-files.md) - One file per entry in docs/log.d/, because every branch met at the top of docs/log.md and GitHub ignores merge=union.
* [Issue for an update pull request](update-issue-fallback.md) - Where GitHub Actions may not open the weekly update pull request, an issue asks for it instead of a failed run nobody sees.
* [AGENTS.md for vendor neutrality](agents-md.md) - Agent rules live in AGENTS.md; CLAUDE.md only imports it.
* [Lean agent rules](lean-agent-rules.md) - Shared rules split into core and GTK-app files, kept short, with a token budget; based on measured cost of context files.
* [One accent colour per app](app-accent-colours.md) - Each app has its own accent; light/dark follow the system unless chosen in the app's preferences.
* [HTTP Basic auth at the proxy](proxy-basic-auth.md) - Proxy user name and password kept in the keyring so the proxy login does not return; only for servers that leave the Authorization header alone; the security trade-off.
* [The connection form owns the other certificate hosts](certificate-hosts-in-form.md) - "Other Certificate Hosts" in the shared form, not per app, so the setup page's proxy login hands the certificate to an identity provider behind the same mutual TLS.
* [Code names and visible names](app-names.md) - Repository and app id keep a code name; users see a descriptive name; the agent picks from a few checked names, the owner can change them.
* [Shared Flatpak modules through a git submodule](shared-flatpak-modules.md) - libshumate and protobuf-c live in flatpak/ and apps include them through the toolkit as a submodule; the map set-up stays in the apps.
* [Toolkit versions: plain tags, apps pin the workflows](toolkit-version-pins.md) - Apps call the reusable workflows at the commit of a toolkit tag; the workflow finds its own scripts; a real app is built before a workflow change is tagged.
* [A typed http:// remote address stays allowed](http-remote-address.md) - No refusal and no warning: no scheme means https, and the app cannot tell a VPN address from the open internet.
* [In-app issue reports](in-app-issue-reports.md) - Issues from inside the apps: the user's own token or the prefilled form in the browser; no relay server, device flow later.
* [Agents merge reviewed pull requests](agents-merge.md) - The firm (`identical7`) reviews and merges, once the required checks are green; other sessions stop at an open, green pull request, except owner chat sessions; the owner is the customer and is asked only for what they alone can provide.
* [Owner chat sessions delegate, review and release](owner-chat-sessions.md) - In a session the owner writes in directly, the main agent makes a small change itself and delegates every other one to an Opus subagent at max effort; a fresh one reviews either, and the session merges and releases the change as a new version; tasks from the firm do none of this.
* [Download defaults for offline use](download-defaults.md) - Original quality, Wi-Fi only, nothing automatic, space shown with a remove-all and a 500 MB reserve; the shared engine gets a request function, never credentials.
* [Uploads go through WebDAV beside the media server](upload-channel.md) - A WebDAV folder behind the same proxy and certificate (rclone recommended), hidden part moved into place without replacing a file; not SFTP or SMB.
