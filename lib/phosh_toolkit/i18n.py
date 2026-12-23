"""The toolkit's own texts in the app's language (docs/translations.md).
English until the app calls use(); an app without translations never does,
so it does not end up half German. No GTK."""
from phosh_toolkit import i18n_de

# Language code: English text to translation. Python modules, not .mo
# files: the apps install the package's *.py and need no build step.
CATALOGUES = {"de": i18n_de.TEXTS}

_texts = {}


def use(locale):
    """Show the texts in the language of `locale`, the one the app shows
    its own texts in: "de", "de_AT.UTF-8". English for "", "C" and any
    language without a catalogue. Call it before the first window: a text
    on screen stays as it is."""
    global _texts
    language = locale.split(".")[0].split("@")[0].split("_")[0].lower()
    _texts = CATALOGUES.get(language, {})


def _(text):
    """`text` in the app's language. Placeholders are filled in after it:
    _("Version {version}").format(version=…)."""
    return _texts.get(text, text)


def N_(text):
    """Marks a module constant for the catalogues; _() translates it where
    it is shown."""
    return text
