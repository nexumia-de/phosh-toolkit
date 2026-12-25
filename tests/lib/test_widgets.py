"""Image cache and widgets (needs a display for the widgets)."""
import os
import time

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from phosh_toolkit import images, tasks  # noqa: E402
from phosh_toolkit.images import ImageCache, file_name  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402
from phosh_toolkit.widgets import (Ratio, error_page, loading_page,  # noqa: E402
                                  unparent_children_on_destroy)

def _png():
    """A 1×1 PNG."""
    import struct
    import zlib

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
            + chunk(b"IEND", b""))


PNG = _png()


def test_image_cache_fetches_once(tmp_path):
    fetched = []

    def fetch():
        fetched.append(1)
        return PNG

    cache = ImageCache(tmp_path / "images", tasks.run, memory=1)
    results = []
    cache.load("a-1.png", fetch, results.append)
    cache.load("a-1.png", fetch, results.append)   # waits for the first
    run_until(lambda: len(results) == 2)
    assert len(fetched) == 1 and results[0].get_width() == 1
    assert (tmp_path / "images" / file_name("a-1.png")).read_bytes() == PNG
    # Out of memory, from the disk.
    cache.load("b-1.png", fetch, results.append)
    run_until(lambda: len(results) == 3)
    cache.load("a-1.png", fetch, results.append)
    run_until(lambda: len(results) == 4)
    assert len(fetched) == 2 and results[3] is not None


def test_image_cache_keys_from_the_server_stay_in_the_cache(tmp_path):
    # Apps build keys from server tags; a key never chooses the path.
    names = ("../../escaped.png", str(tmp_path / "absolute.png"),
             "a/b.png", "plain-tag-360.png")
    cache = ImageCache(tmp_path / "cache", tasks.run)
    results = []
    for name in names:
        cache.load(name, lambda: PNG, results.append)
    run_until(lambda: len(results) == len(names))
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert sorted(p.name for p in files) == sorted(map(file_name, names))
    assert all(p.parent == tmp_path / "cache" for p in files)


def test_image_cache_removes_old_files_once(tmp_path):
    cache_dir = tmp_path / "cache"
    (cache_dir / "old-subdir").mkdir(parents=True)
    (cache_dir / "old-subdir" / "inner.png").write_bytes(PNG)
    (cache_dir / "Primary-abc-360.png").write_bytes(PNG)
    (cache_dir / ("A" * 64)).write_bytes(PNG)        # not lower-case hex
    keep = cache_dir / file_name("kept.png")
    keep.write_bytes(PNG)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file.png").write_bytes(PNG)
    (cache_dir / "link-to-outside").symlink_to(outside, target_is_directory=True)
    (cache_dir / "file-link").symlink_to(outside / "file.png")
    done = []
    ImageCache(cache_dir, lambda fn, cb: tasks.run(fn, lambda *a: (cb(*a), done.append(1))))
    run_until(lambda: done)
    assert [p.name for p in cache_dir.iterdir()] == [keep.name]
    assert (outside / "file.png").read_bytes() == PNG


def test_the_cleanup_leaves_a_file_that_is_being_written(tmp_path, monkeypatch):
    # The start-up cleanup runs beside the first fetches; here it comes
    # exactly between writing the temporary file and renaming it.
    (tmp_path / "Primary-abc-360.png").write_bytes(PNG)
    replace, removed = os.replace, []

    def cleanup_first(src, dst):
        removed.append(images.remove_old_files(tmp_path))
        replace(src, dst)

    monkeypatch.setattr(images.os, "replace", cleanup_first)
    path = tmp_path / file_name("cover")
    images.write_atomically(path, PNG)
    assert removed == [1]
    assert [p.name for p in tmp_path.iterdir()] == [path.name]
    assert path.read_bytes() == PNG


def test_the_cleanup_removes_a_temporary_file_left_by_a_crash(tmp_path):
    left = tmp_path / f".{file_name('cover')}.k3x_9abc.tmp"
    left.write_bytes(PNG[:20])
    old = time.time() - images.WRITE_TIME - 60
    os.utime(left, (old, old))
    other = tmp_path / ".cover.tmp"      # new, but not one of ours
    other.write_bytes(PNG)
    assert images.remove_old_files(tmp_path) == 2
    assert list(tmp_path.iterdir()) == []


def test_image_cache_reports_failure(tmp_path):
    def fetch():
        raise OSError("gone")
    cache = ImageCache(tmp_path, tasks.run)
    results = []
    cache.load("x.png", fetch, results.append)
    run_until(lambda: results)
    assert results == [None]


def test_image_cache_replaces_a_truncated_file(tmp_path):
    # A write cut short by an older version left a partial file.
    path = tmp_path / file_name("cover")
    path.write_bytes(PNG[:20])
    fetched = []

    def fetch():
        fetched.append(1)
        return PNG

    cache = ImageCache(tmp_path, tasks.run)
    results = []
    cache.load("cover", fetch, results.append)
    run_until(lambda: results)
    assert fetched == [1] and results[0].get_width() == 1
    assert path.read_bytes() == PNG


def test_image_cache_drops_a_broken_file_when_the_fetch_fails(tmp_path):
    path = tmp_path / file_name("cover")
    path.write_bytes(PNG[:20])

    def fetch():
        raise OSError("offline")

    cache = ImageCache(tmp_path, tasks.run)
    results = []
    cache.load("cover", fetch, results.append)
    run_until(lambda: results)
    assert results == [None] and not path.exists()


def test_a_failed_write_leaves_no_file_under_the_final_name(tmp_path, monkeypatch):
    def fail(*args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(images.os, "replace", fail)
    cache = ImageCache(tmp_path, tasks.run)
    results = []
    cache.load("cover", lambda: PNG, results.append)
    run_until(lambda: results)
    assert results[0].get_width() == 1      # shown all the same
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def adw():
    Adw.init()


def test_ratio_height_follows_width(adw):
    ratio = Ratio(2, Gtk.Label(), natural_width=100)
    assert ratio.measure(Gtk.Orientation.VERTICAL, 300)[:2] == (150, 150)
    ratio.set_ratio(1)
    assert ratio.measure(Gtk.Orientation.VERTICAL, 300)[0] == 300
    capped = Ratio(1, Gtk.Label(), max_height=120)
    assert capped.measure(Gtk.Orientation.VERTICAL, 300)[0] == 120


def test_a_collected_ratio_lets_go_of_its_child(adw):
    import gc
    child = Gtk.Label()
    ratio = Ratio(1, child)
    ratio.cycle = ratio       # freed by the garbage collector, as in apps
    del ratio
    gc.collect()
    assert child.get_parent() is None


def test_a_collected_custom_widget_lets_go_of_all_its_children(adw):
    import gc
    class Custom(Gtk.Widget):
        pass
    children = [Gtk.Label(), Gtk.Label()]
    widget = Custom()
    for child in children:
        child.set_parent(widget)
    unparent_children_on_destroy(widget)
    del widget
    gc.collect()
    assert [child.get_parent() for child in children] == [None, None]


def test_pages(adw):
    retried = []
    page = error_page("Offline", "No network", retry=lambda: retried.append(1))
    assert page.get_child().get_label() == "Try Again"
    page.get_child().emit("clicked")
    assert retried == [1]
    assert loading_page().get_child() is not None


def test_style_row_applies_and_reports(adw):
    from phosh_toolkit import style
    manager = Adw.StyleManager.get_default()
    chosen = []
    row = style.style_row("light", chosen.append)
    assert row.get_selected() == 1
    row.set_selected(2)
    assert chosen == ["dark"]
    assert manager.get_color_scheme() == Adw.ColorScheme.FORCE_DARK
    style.apply("system")
    assert manager.get_color_scheme() == Adw.ColorScheme.DEFAULT
    assert style.color_scheme("bogus") == "DEFAULT"


def test_run_until_shows_all_threads_when_it_gives_up(capfd):
    import threading
    from phosh_toolkit.testing import run_until
    release = threading.Event()

    def waiting_worker():
        release.wait(10)

    thread = threading.Thread(target=waiting_worker)
    thread.start()
    try:
        with pytest.raises(TimeoutError):
            run_until(lambda: False, timeout=0.05)
    finally:
        release.set()
        thread.join()
    err = capfd.readouterr().err
    assert "run_until: not reached after 0.05 s" in err
    assert "waiting_worker" in err and "run_until" in err
