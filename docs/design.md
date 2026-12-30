---
type: Guideline
title: Visual design
description: How Phosh apps look: stock libadwaita styling, typography, colour, icons, text and feedback patterns, and how a page is composed (headline state, one kind per list, settings in Preferences), following the GNOME HIG.
tags: [ui, design, libadwaita, hig, guideline]
generated: { by: claude-code/2.1.318, at: 2026-12-16T19:45:00Z }
sources:
  - id: hig-dialogs
    resource: https://developer.gnome.org/hig/patterns/feedback/dialogs.html
    title: GNOME HIG – Dialogs (read 2026-11-05)
  - id: hig-toasts
    resource: https://developer.gnome.org/hig/patterns/feedback/toasts.html
    title: GNOME HIG – Toasts (read 2026-11-05)
  - id: hig-buttons
    resource: https://developer.gnome.org/hig/patterns/controls/buttons.html
    title: GNOME HIG – Buttons (read 2026-11-05)
  - id: hig-styling
    resource: https://developer.gnome.org/hig/guidelines/ui-styling.html
    title: GNOME HIG – UI styling
  - id: hig-writing
    resource: https://developer.gnome.org/hig/guidelines/writing-style.html
    title: GNOME HIG – Writing style
  - id: hig-typography
    resource: https://developer.gnome.org/hig/guidelines/typography.html
    title: GNOME HIG – Typography
  - id: hig-icons
    resource: https://developer.gnome.org/hig/guidelines/ui-icons.html
    title: GNOME HIG – UI icons
  - id: adw-classes
    resource: https://gnome.pages.gitlab.gnome.org/libadwaita/doc/1-latest/style-classes.html
    title: libadwaita style classes
  - id: adw-vars
    resource: https://gnome.pages.gitlab.gnome.org/libadwaita/doc/1-latest/css-variables.html
    title: libadwaita CSS variables
  - id: adw-styles
    resource: https://gnome.pages.gitlab.gnome.org/libadwaita/doc/1-latest/styles-and-appearance.html
    title: libadwaita styles and appearance
  - id: adw-news
    resource: https://gitlab.gnome.org/GNOME/libadwaita/-/blob/main/NEWS
    title: libadwaita NEWS (1.6 CSS variables, 1.7 .dimmed)
  - id: hig-banners
    resource: https://developer.gnome.org/hig/patterns/feedback/banners.html
    title: GNOME HIG – Banners (read 2026-12-16)
  - id: hig-boxed-lists
    resource: https://developer.gnome.org/hig/patterns/containers/boxed-lists.html
    title: GNOME HIG – Boxed lists (read 2026-12-16)
  - id: hig-placeholders
    resource: https://developer.gnome.org/hig/patterns/feedback/placeholders.html
    title: GNOME HIG – Placeholder pages (read 2026-12-16)
  - id: hig-menus
    resource: https://developer.gnome.org/hig/patterns/controls/menus.html
    title: GNOME HIG – Menus (primary menu items, read 2026-12-16)
  - id: hig-drop-downs
    resource: https://developer.gnome.org/hig/patterns/controls/drop-downs.html
    title: GNOME HIG – Drop-down lists (read 2026-12-16)
  - id: hig-switches
    resource: https://developer.gnome.org/hig/patterns/controls/switches.html
    title: GNOME HIG – Switches (read 2026-12-16)
  - id: hig-principles
    resource: https://developer.gnome.org/hig/principles.html
    title: GNOME HIG – Design principles (read 2026-12-16)
  - id: adw-prefs-dialog
    resource: https://gnome.pages.gitlab.gnome.org/libadwaita/doc/1-latest/class.PreferencesDialog.html
    title: libadwaita AdwPreferencesDialog (the HIG has no preferences page; read 2026-12-16)
  - id: adw-boxed-lists
    resource: https://gnome.pages.gitlab.gnome.org/libadwaita/doc/1-latest/boxed-lists.html
    title: libadwaita boxed lists (row widgets, read 2026-12-16)
  - id: adw-debug
    resource: https://gitlab.gnome.org/GNOME/libadwaita/-/blob/main/src/adw-settings.c
    title: libadwaita adw-settings.c (ADW_DEBUG_* environment variables)
---

# Goal

Every app looks like a well-made, modern GNOME app: libadwaita widgets,
no own theme, clean and calm. Each app is recognisable by **its own
accent colour**; light, dark and high contrast follow the system unless
the user picks a style in the app. The apps look consistent with each
other because everything except the accent stays libadwaita's.
Layout and responsiveness are covered by
[adaptive libadwaita UI](adaptive-libadwaita.md); this page covers looks.

# Rules

1. **Stock widgets and style classes first, custom CSS last.** The HIG asks
   to keep custom styling to a minimum and to build on existing style
   classes and colour variables, which adapt to light, dark and
   high-contrast styles automatically.[^hig-styling] Before writing CSS,
   check the style class list.[^adw-classes] Most needs are covered:

   | Need | Use |
   |------|-----|
   | Main action of a view | `suggested-action` (with `pill` when standalone, e.g. in an `AdwStatusPage`) |
   | Dangerous action | `destructive-action`, confirmed in an `AdwAlertDialog` |
   | Settings, lists of items | `AdwPreferencesGroup` or `GtkListBox` with `boxed-list` |
   | Read-only key/value rows | `AdwActionRow` with `property`, never mixed with other rows in a group ([P2](#page-composition)) |
   | Grouped tile, clickable panel | `card` (on a `GtkButton` it gets hover/press states) |
   | Secondary text | `dimmed` (1.7+), never a hand-set opacity |
   | Numbers that change or align | `numeric` |
   | Buttons over a map or image | `osd` with `circular` or `pill` |
   | Status colour on a label/entry | `success`, `warning`, `error`, `accent` |

2. **Colours only through CSS variables.** When CSS is unavoidable, use
   `var(--accent-bg-color)`, `var(--window-bg-color)`, `var(--border-color)`
   etc.[^adw-vars] Never hard-code hex values or "blue" for UI chrome, and
   never use the GTK 3 named colours (`@theme_bg_color`, …), which do not
   pick up overrides.[^adw-vars]
   **Accent: one per app.** Each app sets its own accent in its
   `style.css` and nothing else of the palette
   ([decision](decisions/app-accent-colours.md)):

   ```css
   :root {
     --accent-bg-color: #00a4dc;          /* the app's colour */
     --accent-fg-color: rgb(0 0 0 / 87%); /* text on it, ≥ 4.5:1 */
   }
   ```

   libadwaita derives `--accent-color` (accent text on the window
   background) from it for light and dark.[^adw-styles] Pick the
   foreground that reaches 4.5:1 on the accent (white on dark accents,
   near-black on light ones) and check the accent text in both styles.
   Record the colour and why in the app's `docs/design.md`. Window,
   view, header bar and card colours stay libadwaita's; the system
   accent is not used.
   **Exception: data colours.** Colours that encode data (radar scale,
   temperature map) are part of the content and may be fixed. They must
   stay legible on light and dark backgrounds, and colour must never be the
   only carrier of information: add labels, a legend or shapes.[^hig-styling]
3. **Typography only through style classes.** Use `title-1`…`title-4`,
   `heading`, `body`, `caption`, `caption-heading`, `monospace`,
   `numeric`.[^adw-classes] No hard-coded font families or sizes, no italics
   for emphasis, no all caps.[^hig-typography] Few levels per view: one
   title, headings, body, captions.
4. **Spacing on a 6 px grid.** libadwaita toolbars use 6 px margins and
   spacing.[^adw-classes] Use 6, 12, 18 or 24 px for `spacing` and margins,
   12 px as the default gap between groups. Let `AdwClamp`,
   `AdwPreferencesPage` and boxed lists do the padding instead of tuning
   margins per widget.
5. **Icons.** UI icons are `*-symbolic` names from the icon theme; reuse
   existing ones before drawing your own.[^hig-icons] A control has either
   an icon or a label, not both (exceptions: pill buttons and
   `AdwButtonContent`).[^hig-icons] Every icon-only button needs a
   `tooltip-text` (touch users never see it, so keep the icon obvious) and
   an accessible label for screen readers. The app
   icon follows the GNOME app icon style (full colour, `.svg`).
6. **Feedback patterns.**
   - Empty, error and offline views: `AdwStatusPage` with an icon, a short
     title and, where it helps, one `pill` button ("Try Again").
   - Transient confirmations and non-fatal errors: `AdwToast` in an
     `AdwToastOverlay`, never custom message bars.
   - Persistent state the user should know about (offline, stale data):
     `AdwBanner` with at most one button, instead of an error in a row
     value ([P4](#page-composition)).
   - Loading: `AdwSpinner` (1.6+) or `AdwSpinnerPaintable` in an
     `AdwStatusPage`; no custom progress animations.
   - Destructive actions (delete, archive, clear): do them at once and
     show an `AdwToast` with an "Undo" button. The HIG prefers undo,
     because people click through confirmation dialogs without reading
     them.[^hig-dialogs][^hig-toasts] Ask first in an `AdwAlertDialog`
     only when undo is impossible (an import that replaces everything,
     sending something to a server).
   - Buttons: at most one `suggested-action` and one `destructive-action`
     per view, short labels, no more than two button widths in a
     window.[^hig-buttons]
7. **Text.** Short and neutral, US English, no "e.g."/"i.e.".[^hig-writing]
   Header capitalisation for titles, header bars, buttons and menu items
   ("Find and Replace"); sentence capitalisation for descriptions, row
   subtitles, check boxes and entries.[^hig-writing] Use proper Unicode:
   `…` for ellipses, `–` for ranges, `×` for dimensions, `°C`, typographic
   quotes. Write units with a space ("12 mm/h"). No trailing period on
   single-sentence texts ([P8](#page-composition)); accounts use
   "Sign In / Sign Out" ([P9](#page-composition)).
8. **Dark and high contrast.** Follow the system style by default
   (`AdwColorScheme.DEFAULT`). Every app offers a style choice in its
   preferences, an `AdwComboRow` "Style" with "Follow System", "Light"
   and "Dark" (`DEFAULT`, `FORCE_LIGHT`, `FORCE_DARK`), stored with the
   app's settings and applied at start-up,[^hig-styling] in the group
   "Appearance" of the `AdwPreferencesDialog` ([P3](#page-composition);
   `phosh_toolkit.style.style_row`). High contrast
   always follows the system. Any custom drawing (maps, charts) reads colours from the style
   (`AdwStyleManager:dark`, `prefers-color-scheme: dark`,
   `prefers-contrast: more`) instead of assuming a light
   background.[^adw-styles]
9. **Where styles live.** If an app needs CSS, put it in one
   `style.css` resource loaded by `AdwApplication` (plus `style-dark.css` /
   `style-hc.css` if needed),[^adw-styles] not in Python strings scattered
   over widgets. Custom classes get an app prefix (`.cirro-swatch`).
10. **Layout files.** Prefer Blueprint or `.ui` files for anything bigger
    than a few widgets, so structure and logic stay apart and patterns can
    be copied between apps consistently.

# Page composition

Which information goes where on a page. Each rule is checkable on a
360×720 screenshot. Reperio's main page is the worked example
(nexumia-de/reperio `docs/design.md`).

- **P1 Headline state first.** A page that shows a state (connected,
  syncing, findable) leads with one headline: icon, `title-1` heading,
  one `dimmed` line. Never make users infer the state from property
  rows. The widget is `phosh_toolkit.headline.Headline`
  ([state headline](shared-connection.md#state-headline-headline)).
  *Why:* the first glance must answer "is it working?".[^hig-placeholders][^hig-principles]
- **P2 One kind per boxed list.** A group holds properties, settings,
  or actions and links, not a mix; no `.property` rows next to
  title-emphasised rows in one group. *Why:* a list reads as one kind
  of thing.[^hig-boxed-lists]
- **P3 Settings in Preferences.** Settings live in an
  `AdwPreferencesDialog` opened from the main menu ("Preferences"),
  not on the main page. Exception: apps whose main page is settings
  (fp6-settings). *Why:* the main page is for the task; the primary
  menu is where people look for preferences.[^hig-menus][^adw-prefs-dialog]
- **P4 Problems in banners, values stay values.** A persistent problem
  goes in an `AdwBanner` with at most one button ("Try Again"). A
  `.property` value is always a value, never an error sentence or
  "Yes, …". *Why:* banners are for persistent states; a row value is
  read as data.[^hig-banners][^hig-boxed-lists]
- **P5 Diagnostics only while abnormal.** Rows that exist to diagnose
  (last error, retry count, service state) show only while something
  is wrong, or sit in a "Details" expander. *Why:* healthy pages stay
  short.[^hig-principles]
- **P6 Effects, not internals.** No daemon, protocol, host or error-code
  names in primary UI; say the effect ("Commands arrive within 5
  minutes", "Not available on this system"). Technical detail goes in a
  "Details" expander, the log and the problem report. *Why:* users act
  on what happens, not on how.[^hig-writing]
- **P7 Row type by job.** `AdwSwitchRow` for on/off; `AdwComboRow` for
  one of a few, with a short or no subtitle; `AdwActionRow` with
  `go-next-symbolic` for drill-down; `adw-external-link-symbolic` for
  links that open the browser; `.property` for read-only values;
  `AdwButtonRow` for actions on a list. At most two controls per row.
  *Why:* the row's look promises what a tap does.[^adw-boxed-lists][^hig-switches][^hig-drop-downs]
- **P8 No trailing period** on single-sentence subtitles, descriptions,
  banners and toasts; periods only between sentences. *Why:* HIG
  writing style.[^hig-writing]
- **P9 Account row.** The account is one row in Preferences: username
  as title, server as subtitle, an avatar icon, a destructive "Sign
  Out" suffix button confirmed in an `AdwAlertDialog`: signing out
  drops the session and keys, so a toast cannot undo it (the rule 6
  exception). All apps say "Sign In / Sign Out", never "Log In / Log
  Out". *Why:* one place and one word for the same thing in every
  app.[^hig-dialogs][^hig-writing]
- **P10 Order by importance or task.** Lists follow importance or the
  order people use things (Locate, Ring, Lock), never code or
  alphabetical sort order. *Why:* the first row is the one most
  wanted.[^hig-principles]
- **P11 Every state screenshotted.** A review covers every state
  (working, starting, failing, empty, each setting that changes text)
  at 360×720 ([screenshot testing](screenshot-testing.md)). A value
  that collapses to "…" fails the review. *Why:* states nobody looked
  at are where the layout breaks. (Project rule, from the Reperio review.)

# Version notes

| Feature | libadwaita |
|---------|------------|
| CSS variables (`var(--accent-color)` …) | 1.6[^adw-news] |
| `AdwSpinner`, `AdwBottomSheet` | 1.6 |
| `.dimmed` (replaces deprecated `.dim-label`) | 1.7[^adw-news] |
| `.document` | 1.8[^adw-classes] |

Flatpak builds use the GNOME runtime (51 in the current manifests), which
has all of these. Host builds and
[`scripts/screenshot.sh`](screenshot-testing.md) on Ubuntu 24.04 run
libadwaita 1.5 and GTK 4.14: `.dimmed` has no effect there and `var(--…)`
does not parse. Host screenshots can therefore look slightly off for
these features; judge them in a Flatpak build.

# Review checklist

Use this when reviewing a UI change, together with the 360×720 screenshot:

- [ ] No new CSS that a style class or widget already covers.
- [ ] No hard-coded colours or font sizes in UI chrome; the accent only
      in the app's `:root` block.
- [ ] Exactly one `suggested-action` per view at most.
- [ ] Every page opened from another page swipes back from left to right
      ([adaptive UI](adaptive-libadwaita.md), rule 9; checked on the
      phone).
- [ ] On the phone, the page's most used actions are in a bottom bar and
      the header bar holds only title, back and menu
      ([adaptive UI](adaptive-libadwaita.md), rule 10).
- [ ] Targets are at least 44×44 px; nothing needs hover; long-press
      actions are also in a menu or behind a button (rule 11).
- [ ] No text field takes the focus when a page opens (the on-screen
      keyboard would cover the page).
- [ ] Destructive actions offer Undo in a toast instead of asking first.
- [ ] Every icon-only button has a tooltip and an accessible label.
- [ ] Empty/error/offline states use `AdwStatusPage`, `AdwToast` or `AdwBanner`.
- [ ] Capitalisation and Unicode as in rule 7; no trailing period on
      single-sentence texts (P8); "Sign In / Sign Out" (P9).
- [ ] A state page leads with one headline state (P1); each boxed list
      holds one kind of row (P2); row types fit their job (P7); lists
      in task order (P10).
- [ ] Settings in the Preferences dialog, not on the main page (P3);
      problems in a banner, property values are values (P4);
      diagnostics only while abnormal (P5); no internal names in
      primary UI (P6).
- [ ] Every state screenshotted at 360×720; no value collapses to "…"
      (P11).
- [ ] The style choice in the preferences switches light and dark at
      once and survives a restart.
- [ ] Looks right in dark style (`ADW_DEBUG_COLOR_SCHEME=prefer-dark`) and
      high contrast (`ADW_DEBUG_HIGH_CONTRAST=1`).[^adw-debug]

[^hig-dialogs]: GNOME HIG – Dialogs
[^hig-toasts]: GNOME HIG – Toasts
[^hig-buttons]: GNOME HIG – Buttons
[^hig-styling]: GNOME HIG – UI styling
[^hig-writing]: GNOME HIG – Writing style
[^hig-typography]: GNOME HIG – Typography
[^hig-icons]: GNOME HIG – UI icons
[^adw-classes]: libadwaita style classes
[^adw-vars]: libadwaita CSS variables
[^adw-styles]: libadwaita styles and appearance
[^adw-news]: libadwaita NEWS (1.6 CSS variables, 1.7 .dimmed)
[^adw-debug]: libadwaita adw-settings.c (ADW_DEBUG_* environment variables)
[^hig-banners]: GNOME HIG – Banners
[^hig-boxed-lists]: GNOME HIG – Boxed lists
[^hig-placeholders]: GNOME HIG – Placeholder pages
[^hig-menus]: GNOME HIG – Menus
[^hig-drop-downs]: GNOME HIG – Drop-down lists
[^hig-switches]: GNOME HIG – Switches
[^hig-principles]: GNOME HIG – Design principles
[^adw-prefs-dialog]: libadwaita AdwPreferencesDialog
[^adw-boxed-lists]: libadwaita boxed lists
