---
type: Concept
title: Folders the user chooses
description: The folder list preferences group, the single folder row and the download folder outside the app that Nauta and Ephyra share - file chooser portal, saved paths, missing folders, readable names that every file system accepts.
tags: [shared-code, folders, downloads, portal, flatpak, gtk, python]
resource: ../lib/phosh_toolkit/folders.py
generated: { by: claude-code/2.1.332, at: 2026-12-22T12:00:00Z }
sources:
  - id: issue-114
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/114
    title: phosh-toolkit, Folders (what the apps need)
---

# Why

Nauta lists music folders (nexumia-de/nauta#116), Ephyra video folders
(nexumia-de/ephyra#73), and both keep their downloads in a folder the
user chooses, e.g. on the microSD card, under names other players read
(nexumia-de/nauta#117, nexumia-de/ephyra#72)[^issue-114]. The chooser
and the engine parts are here, once ([code reuse](decisions/code-reuse.md)).

# Modules

| Module | GTK | Job |
|---|---|---|
| `folders` | no (GLib) | `FolderList(paths, default, default_on)`: the default XDG folder (`"MUSIC"`, `"VIDEOS"`, …) first, switched off but not removed; added folders; `add()`, `remove()`/`restore()` for Undo, `active()`, `Folder.missing`; `is_missing()` |
| `folder_picker` | yes | `choose_folders(parent, title, done, multiple=True)`: `Gtk.FileDialog`, in the Flatpak the file chooser portal. Closing it does nothing; any other error (the portal failed) is logged as a warning |
| `folder_group` | yes | `FolderGroup(folders, title, description)`: an `Adw.PreferencesGroup` with a row per folder, **Add Folder…**, remove with an Undo toast, signal `changed` |
| `folder_row` | yes | `FolderRow(title, path, placeholder="In the App")`: one folder (the download folder); signal `changed`, `path`; a reset button back to the placeholder with an Undo toast |

# How an app uses it

```python
music = FolderList(settings.music_folders, default="MUSIC",
                   default_on=settings.music_default_on)
group = FolderGroup(music, "Music Folders")
group.connect("changed", lambda g: save(music.paths, music.default_on))
scan(music.active())
```

- The app saves `paths` (a list of strings) and `default_on`; nothing
  else. `FolderRow` for a single folder: `row.path` is None for "In the
  App", the app saves it and passes it as `Downloader(root, …)`. While
  a folder is set, the row has a reset button (**Use App Folder**,
  `reset_label`) that goes back to the placeholder with an Undo toast,
  e.g. when the card is gone for good.
- Paths are kept exactly as the chooser gave them. In the Flatpak that
  is a document portal path (`/run/user/<uid>/doc/<id>/<name>`), which
  stays valid after a restart; it is never resolved to another path.
  No filesystem permission is needed for it. The default folder needs
  `--filesystem=xdg-music:ro` (`xdg-videos:ro`), the app's manifest.
- A folder that is not there (card out, grant revoked) stays in the list,
  shown with a warning and "Not available"; `active()` leaves it out
  until it is back. Nothing is dropped.
- The removal toast is shown by the nearest ancestor with `add_toast`
  (the preferences dialog); without one, there is no Undo.

# Download folder (`downloads`, `download_storage`, `download_fetch`)

Details of the engine: [downloads](downloads.md#a-folder-outside-the-app).

- `Downloader(root, …, state_dir=…, external=True, used=…)`: `queue.json`
  in `state_dir`; the folder holds media files only. Default
  (`state_dir` None, `external` False) is unchanged: everything in
  `root`.
- Unfinished files are hidden: `.<name>.part`, `.<name>.part.json`.
- `safe_name(text, suffix="")`: a readable path part from server data.
  Replaced by `_`: `/` and `<>:"\|?*`; control characters become a
  space; leading dots, trailing dots and spaces go; at most
  `NAME_LIMIT` (240) bytes of UTF-8 including the suffix, so that the
  hidden `.<name>.part.json.tmp` still fits the 255 bytes of FAT; the
  suffix is added after the cut and survives; empty gives `Unknown`.
  `unique_name(name, taken)` numbers collisions: `Song (2).flac`,
  case-insensitive (FAT).
- Room and the 500 MB `RESERVE` are measured on the file system of
  `root` (`shutil.disk_usage`), not of the app's data directory.
- `root` missing or not writable, or a write error after it went away:
  `Downloader.blocked` is a `DownloadError` of kind `folder` (`FOLDER`),
  the queue is kept, `resume()` clears it. An `external` root is never
  created (on a removed card that would fill the phone).
- Deleting: `remove_all()` deletes the directory; use it only for the
  default in-app root. In the user's folder the app deletes its own
  files and the folders that became empty; `remove_parts(root)` removes
  leftover hidden part files.

# On FAT and exFAT

- Parts are opened with mode `0600` and never `chmod`ed, `fchmod` is not
  used by the engine, so a file system that ignores modes works. No
  symlinks are made (`O_NOFOLLOW` only refuses them).
- The rename of the finished file over the target and the directory sync
  (errors ignored) are POSIX calls that the kernel's vfat/exfat drivers
  implement. Checked on an exFAT image through FUSE (below); **not yet on
  a card in the phone** with the kernel driver: a step for the owner in
  [owner checks](owner-checks.md#download-folder-on-a-microsd-card-issue-114).
- A card pulled out during a write makes `stat()` on the folder fail
  with `EIO` (kernel) or `ENOTCONN` (FUSE), not `ENOENT`; `Path.is_dir()`
  raises those. `root_problem()` takes any such error as "not there", so
  the queue blocks with kind `folder` instead of ending the worker thread
  with the job left running (found by the FUSE check below).

## Check on an exFAT image (2026-12-17, cloud container)

The container's kernel has no vfat or exfat driver, so the images were
mounted through FUSE: `exfat-fuse` 1.4.0 on a loop device
(`mkfs.exfat`), `fusefat` for FAT16. This exercises the engine on the
file system's rules (no hard links, no symbolic links, no modes), not
the phone's kernel driver.

- exFAT: `test_download_folder.py`, `test_download_fetch.py`,
  `test_downloads.py` and `test_download_queue.py` with `--basetemp` on
  the image: 117 passed, 6 failed, all expected: four tests cannot make
  their symbolic link (`ENOSYS`; the engine never makes one) and two
  check mode `0600`, which exFAT does not store (the files show `0777`).
  `queue.json` is in `state_dir` in the app's data, so it stays private.
- Card pulled during a download (a script, not in the suite): a 4 MiB
  download at 512 KiB/s, the FUSE daemon killed after 3 s. Result:
  `blocked` kind `folder`, queue kept, no `failed` event; `fsck.exfat`
  clean; after remounting, `resume()` continued with `Range:
  bytes=1572840-` and the file was complete and equal, with no part
  left. Before the `root_problem()` fix the worker thread died.
- `fusefat` is not usable for this: it refuses `ftruncate()` and writes
  at an offset into an existing file (`EPERM`) and returned corrupted
  data after a resume, so its failures say nothing about the kernel's
  vfat driver.

# Verified (2026-12-17, cloud container, Python 3.12)

- `tests/lib/test_folders.py` (model with fake portal paths, group and
  row on a display), `tests/lib/test_download_folder.py` (`safe_name`,
  collisions, hidden parts, state directory, missing folder, write error
  after the card went), the existing download tests with the new part
  names.
- Screenshot of `FolderGroup` and `FolderRow` in an `AdwPreferencesPage`
  at 360×720 (scale 1): no horizontal scrolling, missing folders marked,
  the reset button only on a row with a folder. Not at desktop size.

# Verified (2026-12-22, cloud container, Python 3.13)

- Screenshots of the same page at 360×720 and 1000×700 (scale 1). They
  showed that `FolderRow` indented its title by the spacing of its
  hidden warning icon, so it did not line up with the rows around it;
  the icon is now added only while the folder is missing, as in
  `FolderGroup`. Test in `test_folders.py`.
- `test_download_card.py` patches `os.stat` instead of `Path.stat`, so
  it keeps working when `Path.is_dir()` calls `os.path.isdir()`
  (Python 3.14). On Python 3.13 and older all 3 tests still fail
  without the `OSError` guard in `root_problem()`; on 3.14
  `os.path.isdir()` returns False itself, so the guard only matters
  before 3.14.
