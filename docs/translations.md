---
type: Concept
title: Translations of the toolkit's texts
description: How a translated app gets phosh_toolkit's own texts (What's New, Report a Problem, the Style row) in its language - one call of i18n.use(), a German catalogue in the package, English by default - and why the toolkit brings the catalogue.
tags: [translations, german, i18n, shared-code]
resource: ../lib/phosh_toolkit/i18n.py
generated: { by: claude-code/2.1.326, at: 2026-12-23T15:10:00Z }
---

# Translations of the toolkit's texts

`phosh_toolkit` shows some texts itself. They are English until the app
says which language it shows its own texts in (#207):

```python
from phosh_toolkit import i18n

# in the application's __init__, before feedback.install():
i18n.use(locale)    # "de", "de_AT.UTF-8"; English for "" and "C"
```

- One call serves every toolkit text. An app without translations does
  not call it and changes nothing: the toolkit never looks at the system's
  language itself, or an English app would get German dialogs.
- Call it before the first window. A text on screen stays as it is.
- Languages: German (`i18n_de.py`, with "du", as Day Planner writes).
  Another language is a module like it and a line in `i18n.CATALOGUES`.

## What is translated

| Text | Translated |
|---|---|
| Toast and dialog of `whats_new` | yes; the release notes in it are the metainfo's and stay English, "Nightly 1.5" is the same in German |
| The date in that dialog | its order; the month's name comes from the process locale (`LC_TIME`) |
| Dialog of `feedback` | yes; the issue it makes has English headings and labels, as the project reads it. The token's name in the keyring is English |
| `style.style_row` | yes |
| Connection form, downloads, folders, uploads, place search, location, `widgets` | not yet: only untranslated apps use them. Mark their texts when a translated app needs them |

## Adding or changing a text

- `_("text")` where it is shown, `N_("text")` around a module constant
  that `_()` translates later. Placeholders are filled in after it:
  `_("Version {version}").format(version=…)`, never an f-string.
- A function that calls `_()` must not have a parameter or variable `_`:
  name unused arguments `*_args`.
- Every catalogue has exactly the marked texts with the same placeholders;
  `tests/lib/test_i18n.py` fails otherwise.
- The toast's title keeps the version as its last word (the line breaks
  before it with Large Text) and must fit at 360 px next to the button.
  "Update auf 0.10.12" does; `tests/lib/test_whats_new.py` measures it.

## Why this way

- **The toolkit brings the texts**, not each app: `xgettext` in an app
  does not see the toolkit's texts, so a text changed here would silently
  turn English there, and two translated apps would each translate the
  same dialog.
- **A Python dictionary, not gettext's `.mo` files**: the apps install
  `lib/phosh_toolkit/*.py` and nothing else. A catalogue that has to be
  compiled and installed would change every app's manifest.
