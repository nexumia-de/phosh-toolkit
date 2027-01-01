---
type: Concept
title: Closed pages are freed
description: Why an app's closed pages, dialogs and windows stay in memory for good, how phosh_toolkit.closing frees them, what an app has to observe, and what was measured in each app.
tags: [shared-code, memory, navigation, gtk, pygobject]
resource: ../lib/phosh_toolkit/closing.py
generated: { by: claude-code/2.1.332, at: 2026-12-23T22:00:00Z }
sources:
  - id: reperio-113
    resource: https://github.com/nexumia-de/reperio/issues/113
    title: Reperio, the main window stays in memory after it is closed
  - id: nauta-180
    resource: https://github.com/nexumia-de/nauta/issues/180
    title: Nauta, closed pages are never freed
  - id: toolkit-200
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/200
    title: phosh-toolkit, check the other apps and share Nauta's helper
  - id: toolkit-232
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/232
    title: phosh-toolkit, a page replaced with the focus in it stays
  - id: toolkit-253
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/253
    title: phosh-toolkit, closed windows can be destroyed on a worker thread
  - id: toolkit-256
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/256
    title: phosh-toolkit, a closed window with a split view can crash the app
  - id: toolkit-323
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/323
    title: phosh-toolkit, libadwaita 1.10 keeps a breakpoint whose bin is gone
  - id: adw-breakpoint-fix
    resource: https://github.com/GNOME/libadwaita/commit/f2e30ed1ea41b2238acda1cf2af232f61a48a17d
    title: "libadwaita, breakpoint-bin: Fix breakpoint leaks"
---

# Why they stay

A button's handler that refers to its page (`self._on_save`, a lambda
with `self`) keeps the page alive: page → its content → button → handler
→ page. Python's cycle collector follows a widget's handlers only while
nobody but Python holds the widget, and the button's parent holds it
too.[^nauta-180] Every app connects handlers this way, so nearly every
page and dialog stayed until the app quit ([measured](#measured)).

# How an app frees them

```python
closer = closing.Closer("nauta")        # the app's Python package
closer.follow(window, window.nav)       # once, when the window is built
```

`follow()` watches the navigation view's `popped` and the window's
dialogs (a window without a navigation view: `follow(window)`). Once a
page has no parent any more (it is drawn while it slides out), it loses
its content and its attributes that are widgets in it; GTK then frees the
content with its handlers. `nav.replace()` pops nothing: use
`closer.replace(nav, pages)`. Both move the keyboard focus out of the
leaving page ([why](#findings)); a focus in a page that remains or in a
dialog stays where it is.

Only classes of the app's package and plain `Adw.Dialog` and
`Adw.AlertDialog` are emptied, not the toolkit's own pages.

# Closed windows

An app that runs on without a window (a tracker, a device client) keeps
each closed one: its actions, the handlers on its navigation view and its
pages refer to it.[^reperio-113] Next to `follow()` it calls

```python
closer.free_window(window)              # once, when the window is built
```

Once the window is closed for good, its pages and open dialogs are emptied
as above, its actions are removed, and it loses its content and the
attributes that are widgets in it. Hiding a window changes nothing. A
page with `waiting` keeps its fields until the answer came, also in a
split view.

What is left of the window are often Python objects that refer to each
other (a helper that knows its window), which only Python's cycle collector
frees. In Cirro a worker that ran it destroyed the closed windows on its
own thread, where GTK must not be used.[^toolkit-253] So `free_window()` runs
it on the main loop right after the window is emptied, and again every 5 s,
12 times at most, while something still holds the window, such as a worker
whose request has not ended (`collector.free()`). An app needs no
`gc.collect()` of its own for this, and must not call it on a worker.

It is a call of its own, not a part of `follow()`: the window's late
answers must ask `closing.closed(self)` first, and an app whose process
ends with its window needs none of it. What outlives the window (a store,
a player, a timer) must let go of its handlers in `unrealize`, **not in
`destroy`**: GTK 4 emits `destroy` only when nothing holds the window any
more, so it never came for a window that stays (GTK 4.14.5).

# Collected on the main loop only

A page or dialog is mostly gone as soon as it is emptied, without the
collector. One that refers to itself (a handler on its own signal) stays
until the collector runs: tried with a page, one with a header bar, a
dialog, preferences and an alert, `gc.disable()`, versions as
[below](#measured).[^toolkit-253] A `Closer` therefore turns off Python's
automatic runs, which can come on a worker, and leaves them to the timer of
[`collector`](shared-connection.md#modules), at the latest after 5 minutes
of use. Pages are not collected at once like windows: a run looks at every
object of the app and would hold up the way back to the page below.

# What the app has to observe

- **Late answers.** A worker's result (`tasks.run`), a timer or an idle
  callback asks `closing.closed(self)` before it touches the page: its
  widgets are gone, `self.list` raises `AttributeError`.
- **Pages shown again.** A page or dialog that the app holds and opens
  again (Taberna's filter page) would come back empty: wrap it in
  `closing.keep(page)`.
- **An answer that still reads the fields** (saving a form): the page has
  a property `waiting` that is `True` until the answer came; it is
  emptied after that. Any other value, such as a widget of that name,
  does not count.
- **Pages in a dialog's own navigation** are not followed: a subpage that
  the user leaves while the `Adw.PreferencesDialog` stays open, and the
  pages of an `Adw.NavigationView` inside an `Adw.Dialog`, stay if they
  hold themselves (tried in a bare window). Their handlers use
  `widgets.weakly()` (module `weak`). A subpage still open when the preferences close is
  freed.
- **Widgets inside the page** that hold themselves, because their own
  children call them (a row, a preferences group, a menu), also hold the
  page if they refer to it. They connect with `widgets.weakly()`
  ([toolkit widgets](shared-connection.md#closed-pages-weakly)). The same
  goes for the actions of a `Gio.SimpleActionGroup` the page inserts, and
  for a widget's own gesture: Pulsus's charts stayed although their page
  was freed (nexumia-de/pulsus#78).
- **An `Adw.Breakpoint` inside the page** is never freed in the GNOME 51
  runtime, and what its handlers refer to stays with it
  ([why](#findings)): connect `apply` and `unapply` with
  `widgets.weakly()`. `add_setter()` is safe for the widget it sets; only
  a widget given as the *value* (a header's `title-widget`), or the one it
  replaces, must not have strong handlers that lead back to the page. The
  same goes for the window's own breakpoints when `free_window()` is to
  free it.
- **Objects that outlive the page** (settings, the player) must not keep
  its handlers: disconnect them when it is closed.
- **A test** as in Nauta's `tests/test_closed_pages_ui.py`: open and close
  each page, then nothing of it is left. Watch the widget with
  `page.weak_ref()`, not with Python's `weakref.ref(page)`: with PyGObject
  3.56 the Python object goes while the widget is still shown, so a dead
  `weakref` proves nothing (nexumia-de/taberna#125).

# Measured

On 2026-12-23, Ubuntu 24.04, GTK 4.14.5, libadwaita 1.5.0, Xvfb, demo
data: each page opened and closed 8 to 10 times, a weak reference to
each, `gc.collect()`.[^toolkit-200] "Stay" means that every one of them
stayed. In the last column the app's code was unchanged, except that the
probe called `Closer(…).follow()`.

| App | Stay | Freed without help | Still stay with `Closer` |
|---|---|---|---|
| Ephyra | detail pages (film, series, season, album), search, preferences | shelf | preferences |
| Vestigia | statistics, preferences | – | preferences |
| Pensum | task, planner, notes, search, preferences | archive | planner |
| Pulsus | metric, preferences | workout | – |
| Mirage | tracks, host setup, preferences | places | – |
| Taberna | place | – | place |
| Reperio | account, preferences | – | preferences |
| Cirro | warnings, preferences | – | – |
| FP6 Settings | push server dialog | preferences | – |

What still stays has a widget or action inside that holds itself, by the
code: Pensum's planner its action group's `activate`, Taberna's place
page its `LinkMenu` (confirmed with `gc.get_referrers`), the three
preferences a group or page of the app (not traced one by one).

Memory of Ephyra's process from the 5th to the 30th time the page of a
series was opened and closed, one run each: 295 → 319 MB before,
301 → 310 MB with `Closer`.

In Mirage's own test its places page with one saved place stayed too, as
did its coordinate, place and route dialogs; with `Closer` all are freed
(nexumia-de/mirage#77).

FP6 Settings' Trust Network dialog stayed too. `Closer` frees it, except
the last one opened, which its group held in an attribute: the group now
lets go of it when it closes (nexumia-de/fp6-settings#26).

In Taberna's whole window (Ubuntu 26.04, libadwaita 1.9) its preferences
stayed too, and so did the pins of every earlier search and the rows of
removed favourites, which called themselves from their own children. With
`Closer` and `weakly()` all are freed (nexumia-de/taberna#125).

Cirro's layer picker stayed too, even with `Closer`: its rows held
themselves and now connect with `weakly()` (nexumia-de/cirro#172).

Ephyra's player and genre pages stayed as well, held by a helper object,
the music cover and the library's grid in them. With `Closer` and weak
handlers they and its preferences are freed (nexumia-de/ephyra#169). A page
replaced with the keyboard focus in its back button, as the player at every
next track, stayed until `Closer` moved the focus
([findings](#findings)). A class
of the app that sets an attribute `_closed` of its own, there a dialog, is
never emptied: `closed()` reads that name.

Pages with an `Adw.BreakpointBin` in the GNOME 51 runtime (GTK 4.24.2,
libadwaita 1.10.0, x86_64, Xvfb), 2027-01-01, the apps' own tests for
closed pages in their nightly bundles:[^toolkit-323]

| App | Page | Its breakpoint | Result |
|---|---|---|---|
| Pensum `3686f85` | place, run | setters | freed |
| Pensum | Journeys | setters | not tried: the window keeps this page and shows it again |
| Ephyra `010e364` | player of a track | setter, weak handlers | freed |
| Vestigia `f215ed5` | history | setters | freed after signing out |
| Pulsus `bea8608` | home with Today | setters (one with a widget as value), strong handlers | not freed when a probe replaced it; the app never does, the page lives as long as the window. Not traced whether the breakpoint alone holds it |

In Vestigia's own test its visit, history, setup and two-factor pages
stayed, too. With `Closer`, and `weakly()` in the preferences' tracking
page and certificate group (what held them) and in the widgets of the
history page, all are freed (nexumia-de/vestigia#96).

Not measured: pages not named here, the phone, and in the GTK of the GNOME
runtime any page but those with an `Adw.BreakpointBin` above. In the first
table, Taberna's page was opened in a bare window, because its main page
needs libadwaita 1.6.

Closed windows, same day and versions, one window each, closed 0.5 s
after it was shown, then `free_window()` called from the
probe:[^reperio-113]

| App | Without | With `free_window()` |
|---|---|---|
| Reperio (its `Application`, 4 windows) | all stay | freed |
| Vestigia | stays | freed |
| Mirage, Cirro | stays | still stays, cause not traced |
| Pensum | stays | still stays, its tracker bar, notes and task rows are freed; cause not traced |

# Findings

- A window destroyed under an open preferences dialog stayed with it when
  the focus was in the dialog; `free_window()` takes the focus out
  first.[^reperio-113]
- **No `run_dispose()`** on the parts of a closed page: it crashed in
  PyGObject or looped for ever in `gtk_widget_unparent()`, GTK
  4.14.5.[^nauta-180]
- libadwaita 1.5.0 forgets `Adw.Dialog.close()` while the dialog still
  opens; tests repeat it.
- A page that leaves with the keyboard focus in its header bar's back
  button stays, emptied, held by something outside Python (measured on
  2026-12-23, versions as above). With the focus in another widget of the
  page it was freed. `nav.replace()` always leaves the focus there;
  `nav.pop()` only if nothing on the page below takes it. GTK puts it
  there by itself when it is the first widget that takes it, so
  `Closer` takes it out first and gives it to the new page.[^toolkit-232]
  Not tried: whether a later touch or key event frees the page, and newer
  GTK.
- `child_focus()` on a page without a size yet takes the first text field
  before the back button above it (versions as above), which opens the
  on-screen keyboard: `Closer` waits until the page is laid out.
- libadwaita 1.5.0 keeps a page that is replaced while it still slides in:
  Reperio's account form stayed 3 of 3 times when it was replaced at once,
  also with the focus moved, and never 0.4 s later. A bare page did not
  stay. `Closer` does not help there; a test waits for the page
  first.[^toolkit-232]
- **A split view must outlive libadwaita's idle callback.** Turning the
  page of a collapsed `Adw.NavigationSplitView` (`set_show_content()`)
  adds an idle callback that writes into the view without a reference to
  it; a view freed before that is written to afterwards, and the app
  crashes later, anywhere. `Closer` empties at a higher priority, so it
  holds the split views of what it empties (window, page or dialog) until
  the callback ran, and collects a window only after that. Read in the
  source of 1.5.0 and 1.9.1 (`changing_page_done_cb`);
  `Adw.OverlaySplitView` adds no such callback in either. A bare window
  closed right after the change, 3 times under valgrind (versions as
  above): 3 invalid writes before, none now. Cirro's tests of a
  closed window, seven runs side by side, crashed in 6 of 21 runs before
  and in none of 21 now.[^toolkit-256] Not covered: a split view that the
  app itself removes right after such a change.
- **libadwaita 1.9.0 to 1.10.0 never frees a breakpoint.**
  `Adw.BreakpointBin` takes over the reference of `add_breakpoint()` and
  never drops it, neither when it goes nor in `remove_breakpoint()`
  (read in the source of 1.9.0, 1.9.3, 1.9.4 and 1.10.0; 1.5.0 to 1.8.0
  free their breakpoints when the bin goes). Fixed upstream on
  2026-10-20,[^adw-breakpoint-fix] after 1.10.0; no release had it on
  2027-01-01. Do not drop the reference by hand: with the fix that is
  one too many, as its commit message warns. Tried in a bare window with
  1.10.0, applied and not applied:[^toolkit-323] the breakpoint always
  stays; a strong handler keeps its widgets, a weak one does not; a
  setter holds its widget weakly (`g_object_weak_ref`), but the value it
  sets and the value it found strongly, so a widget among those with a
  strong handler to the widgets around it keeps them all. The last
  happens with 1.5.0 as well, in some states only. The breakpoints of an
  `Adw.Window` gave the same results once it was destroyed.
- A popover menu whose row goes first crashes GTK: Nauta opens menus
  through its `actions.popup()`.[^nauta-180]

[^reperio-113]: nexumia-de/reperio#113.
[^nauta-180]: Nauta's `docs/closed-pages.md` and nexumia-de/nauta#188.
[^toolkit-200]: nexumia-de/phosh-toolkit#200.
[^toolkit-232]: nexumia-de/phosh-toolkit#232 and nexumia-de/reperio#114.
[^toolkit-253]: nexumia-de/phosh-toolkit#253, measured in nexumia-de/cirro#175.
[^toolkit-256]: nexumia-de/phosh-toolkit#256, found in nexumia-de/cirro#177.
[^toolkit-323]: nexumia-de/phosh-toolkit#323, found in nexumia-de/nauta#256.
[^adw-breakpoint-fix]: libadwaita commit `f2e30ed`, "breakpoint-bin: Fix breakpoint leaks".
