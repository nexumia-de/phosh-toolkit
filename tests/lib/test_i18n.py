"""The toolkit's texts in the app's language: the catalogues are complete,
and the toast, the dialogs and the style row show them."""
import ast
import string
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import gi
import pytest

gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from phosh_toolkit import feedback, i18n, style, whats_new  # noqa: E402
from phosh_toolkit import feedback_report as rp  # noqa: E402
from phosh_toolkit.keyring import Keyring  # noqa: E402
from phosh_toolkit.release_notes import Release  # noqa: E402

PACKAGE = Path(i18n.__file__).parent


def marked():
    """Every text in _("…") or N_("…") in the package."""
    found = set()
    for path in PACKAGE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and node.args and \
                    getattr(node.func, "id", "") in ("_", "N_") and \
                    isinstance(node.args[0], ast.Constant):
                found.add(node.args[0].value)
    return found


def placeholders(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def shown(widget):
    """Every text of the widgets under `widget`."""
    texts, waiting = set(), [widget]
    while waiting:
        widget = waiting.pop()
        for name in ("title", "subtitle", "description", "label",
                     "button-label", "tooltip-text"):
            if widget.find_property(name):
                texts.add(widget.get_property(name))
        if isinstance(widget, Adw.ComboRow):
            model = widget.get_model()
            texts |= {item.get_string() for item in model}
        child = widget.get_first_child()
        while child is not None:
            waiting.append(child)
            child = child.get_next_sibling()
    return texts - {"", None}


@pytest.mark.parametrize("code", i18n.CATALOGUES)
def test_a_catalogue_has_every_text_and_no_other(code):
    texts = i18n.CATALOGUES[code]
    assert set(texts) == marked()
    for english, translation in texts.items():
        assert translation
        assert placeholders(translation) == placeholders(english)


@pytest.mark.parametrize("locale, text", [
    ("de", "Hell"), ("de_AT.UTF-8", "Hell"), ("de@euro", "Hell"),
    ("", "Light"), ("C.UTF-8", "Light"), ("POSIX", "Light"),
    ("en_US.UTF-8", "Light"), ("da_DK.UTF-8", "Light")])
def test_the_language_of_a_locale(language, locale, text):
    language("de")
    language(locale)
    assert i18n._("Light") == text
    assert i18n._("No text of the toolkit") == "No text of the toolkit"


def test_english_until_the_app_chooses_whatever_the_system_has(monkeypatch):
    monkeypatch.setenv("LANG", "de_DE.UTF-8")
    monkeypatch.setenv("LANGUAGE", "de")
    assert i18n._("What's New") == "What's New"


def test_whats_new_in_german(language):
    Adw.init()
    language("de")
    toast = whats_new.update_toast(
        i18n._("Updated to {version}").format(version="1.4"))
    assert toast.get_button_label() == "Neuigkeiten"
    dialog = whats_new.WhatsNewDialog([
        Release("1.4.0", "2026-12-23", ("A", "B", "C", "D"))])
    assert dialog.get_title() == "Neuigkeiten"
    texts = shown(dialog.get_child())
    assert {"Version 1.4", "Weitere Verbesserungen und Korrekturen"} <= texts
    # The month's name is the process locale's.
    assert any(t.startswith("23. ") and t.endswith(" 2026") for t in texts)


def test_report_a_problem_in_german_makes_an_english_issue(language):
    Adw.init()
    language("de")
    opened = []
    dialog = feedback.ReportDialog(
        repo="nexumia-de/demo", app_name="Demo", version="1.2.0",
        keyring=Keyring("de.nexumia.Test", {}, memory_env=feedback.TEST_KEYRING),
        client=None, environ={},
        opener=lambda _window, url: opened.append(url))
    assert dialog.get_title() == "Ein Problem melden"
    texts = shown(dialog.get_child())
    german = i18n.CATALOGUES["de"]
    assert {"Problem", "Idee", "Titel", "Was ist passiert", "Senden",
            "Auf GitHub öffnen", "Token anlegen"} <= texts
    assert any(t.startswith("Geht an die öffentliche Issue-Liste von Demo")
               for t in texts)
    assert not texts & {e for e, g in german.items() if e != g}
    dialog.kind_row.set_selected(1)
    assert dialog.text_group.get_title() == "Was möchtest du tun"
    # What goes to the project stays English.
    assert rp.body(dialog.report()).startswith("### What do you want to do")
    dialog.title_row.set_text("Dunkle Karte")
    dialog.open_form()
    query = parse_qs(urlsplit(opened[0]).query)
    assert query["template"] == ["feature.yml"]
    assert query["title"] == ["Dunkle Karte"]


def test_style_row_in_german(language):
    Adw.init()
    language("de")
    row = style.style_row("system", print)
    assert isinstance(row.get_model(), Gtk.StringList)
    assert {"Stil", "Wie das System", "Hell", "Dunkel"} <= shown(row)
