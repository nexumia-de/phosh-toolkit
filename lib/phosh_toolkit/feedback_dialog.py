"""The "Report a Problem" dialog: the user writes a problem or an idea;
with a GitHub token it becomes an issue right away, without one GitHub's
issue form opens in the browser, filled in."""
import logging

from gi.repository import Adw, Gdk, Gtk

from phosh_toolkit import tasks
from phosh_toolkit import feedback_github as github
from phosh_toolkit import feedback_report as rp
from phosh_toolkit.i18n import N_, _
from phosh_toolkit.weak import weakly

log = logging.getLogger("phosh_toolkit.feedback")

# Keyring kind of the user's token.
GITHUB_TOKEN = "github-token"
# A classic token with the public_repo scope can open issues in any
# public repository. A fine-grained token can write only to repositories of
# the owner it is made for, so it works only for members of that owner.
TOKEN_PAGE = ("https://github.com/settings/tokens/new"
              "?scopes=public_repo&description=Report%20a%20Problem")

_KINDS = ((rp.PROBLEM, N_("Problem")), (rp.IDEA, N_("Idea")))
_FAILED = {
    github.NO_ACCESS: N_("GitHub did not accept the token. Check that it may "
                         "write issues in this repository."),
    github.OFFLINE: N_("GitHub cannot be reached right now."),
    github.FAILED: N_("GitHub did not create the issue."),
}
_NOT_SAVED = {
    github.NO_ACCESS: N_("GitHub did not accept the token. Check that it is "
                         "valid and has the “public_repo” scope."),
    github.OFFLINE: _FAILED[github.OFFLINE],
    github.FAILED: N_("GitHub did not check the token."),
}


def launch(window, url):
    Gtk.UriLauncher.new(url).launch(window, None, None, None)


class ReportDialog(Adw.Dialog):
    """`repo` is "owner/name"; `keyring` a phosh_toolkit Keyring that
    keeps the token under GITHUB_TOKEN; `client` a phosh_toolkit http
    Client. `opener(window, url)` opens a web page (tests replace it)."""

    def __init__(self, *, repo, app_name, version, keyring, client,
                 api=github.API, environ=None, opener=launch):
        super().__init__(title=_("Report a Problem"), content_width=480,
                         content_height=680)
        self.repo, self.version = repo, version
        self.keyring, self.client, self.api = keyring, client, api
        self.opener = opener
        self.device = rp.device(environ)
        self.issue_url = None
        # None: none, or the keyring has not answered yet.
        self.saved_token = None
        self._token_known = self._sending = False

        self.toolbar = Adw.ToolbarView()
        self.toolbar.add_top_bar(Adw.HeaderBar())
        self.banner = Adw.Banner(button_label=_("Open on GitHub"))
        self.banner.connect("button-clicked", weakly(self.open_form))
        self.toolbar.add_top_bar(self.banner)
        self.toolbar.set_content(self._form(app_name))
        self.toolbar.add_bottom_bar(self._buttons())
        self.set_child(self.toolbar)
        self._update()
        # Only on opening and after a change: with a locked keyring every
        # lookup opens its password prompt, so none may run per keystroke.
        # In a worker, because the prompt blocks (#279); weakly, because a
        # dialog closed meanwhile has no use for the answer.
        tasks.run(keyring.lookup, weakly(self._on_token_read), GITHUB_TOKEN)

    # Building

    def _form(self, app_name):
        page = Adw.PreferencesPage()
        about = Adw.PreferencesGroup(description=_(
            "Goes to the public issue list of {app_name} on GitHub. Only "
            "what you write here, the app version and the kind of device "
            "are sent.").format(app_name=app_name))
        self.kind_row = Adw.ComboRow(title=_("Kind"), model=Gtk.StringList.new(
            [_(label) for _kind, label in _KINDS]))
        self.kind_row.connect("notify::selected", weakly(self._update))
        self.title_row = Adw.EntryRow(title=_("Title"))
        self.title_row.connect("changed", weakly(self._update))
        about.add(self.kind_row)
        about.add(self.title_row)
        page.add(about)

        self.text_group = Adw.PreferencesGroup()
        self.text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                 accepts_tab=False, top_margin=12,
                                 bottom_margin=12, left_margin=12,
                                 right_margin=12)
        self.text.set_size_request(-1, 160)
        self.text.get_buffer().connect("changed", weakly(self._update))
        frame = Gtk.Frame(child=self.text)
        self.text_group.add(frame)
        page.add(self.text_group)

        direct = Adw.PreferencesGroup(title=_("Send Directly"), description=_(
            "With a GitHub token the issue is created here. Without one, "
            "GitHub opens in the browser with everything filled in."))
        self.token_row = Adw.PasswordEntryRow(title=_("GitHub Token"))
        self.token_row.connect("changed", weakly(self._update))
        self.save_button = Gtk.Button(
            icon_name="document-save-symbolic", valign=Gtk.Align.CENTER,
            tooltip_text=_("Save Token"))
        self.save_button.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Save Token")])
        self.save_button.add_css_class("flat")
        self.save_button.connect("clicked", weakly(self.save_token))
        self.token_row.add_suffix(self.save_button)
        self.help_row = Adw.ActionRow(
            title=_("Create a Token"), activatable=True,
            subtitle=_("Classic, with the “public_repo” scope"))
        self.help_row.add_suffix(Gtk.Image(
            icon_name="adw-external-link-symbolic"))
        self.help_row.connect("activated", weakly(self._on_open_page),
                              TOKEN_PAGE)
        self.saved_row = Adw.ActionRow(title=_("Token Saved"),
                                       subtitle=_("Kept in the keyring"))
        self.forget_button = Gtk.Button(label=_("Forget"),
                                        valign=Gtk.Align.CENTER)
        self.forget_button.add_css_class("flat")
        self.forget_button.connect("clicked", weakly(self.forget_token))
        self.saved_row.add_suffix(self.forget_button)
        for row in (self.token_row, self.help_row, self.saved_row):
            direct.add(row)
        page.add(direct)

        return page

    def _buttons(self):
        """Bottom bar, in thumb reach: the main action on the right."""
        bar = Gtk.Box(spacing=12, margin_top=12,
                      margin_bottom=12, margin_start=12, margin_end=12)
        self.form_button = Gtk.Button(label=_("Open on GitHub"))
        self.form_button.connect("clicked", weakly(self.open_form))
        self.send_button = Gtk.Button(label=_("Send"))
        self.send_button.connect("clicked", weakly(self.send))
        for button in (self.form_button, self.send_button):
            button.add_css_class("pill")
            button.set_hexpand(True)
            bar.append(button)
        return bar

    # State

    def kind(self):
        return _KINDS[self.kind_row.get_selected()][0]

    def report(self):
        buffer = self.text.get_buffer()
        text = buffer.get_text(buffer.get_start_iter(),
                               buffer.get_end_iter(), False)
        return rp.Report(self.kind(), self.title_row.get_text().strip(),
                         text.strip(), self.version, self.device)

    def _on_token_read(self, token, _error):
        """The first answer of the keyring, unless the token was saved
        while it prompted."""
        if not self._token_known:
            self._set_saved_token(token)

    def _set_saved_token(self, token):
        self._token_known = True
        self.saved_token = token
        self._update()

    def token(self):
        return self.saved_token or self.token_row.get_text().strip()

    def _update(self, *_args):
        report = self.report()
        self.text_group.set_title(_(rp.KINDS[report.kind].heading))
        saved = bool(self.saved_token)
        self.token_row.set_visible(not saved)
        self.help_row.set_visible(not saved)
        self.saved_row.set_visible(saved)
        self.save_button.set_sensitive(
            bool(self.token_row.get_text().strip()))
        direct = bool(self.token())
        complete = bool(report.title and report.text)
        self.send_button.set_visible(direct)
        self.send_button.set_sensitive(complete and not self._sending)
        for button, main in ((self.send_button, direct),
                             (self.form_button, not direct)):
            if main:
                button.add_css_class("suggested-action")
            else:
                button.remove_css_class("suggested-action")

    def forget_token(self, *_args):
        self.forget_button.set_sensitive(False)
        tasks.run(_forget, weakly(self._on_forgotten), self.keyring)

    def _on_forgotten(self, left, _error):
        """`left` is the token when the keyring did not let go of it."""
        self.forget_button.set_sensitive(True)
        self.token_row.set_text("")
        self._set_saved_token(left)

    # Actions

    def save_token(self, *_args):
        """Keep the typed token once GitHub accepts it, without sending
        a report."""
        token = self.token_row.get_text().strip()
        if not token or self.saved_token:
            return
        self.banner.set_revealed(False)
        self.save_button.set_sensitive(False)

        def done(kept, error):
            if error is not None:
                reason = getattr(error, "reason", github.FAILED)
                log.warning("token not saved for %s: %s", self.repo, reason)
                self.banner.set_title(_(_NOT_SAVED[reason]))
                self.banner.set_revealed(True)
                self._update()
                return
            log.info("token saved for %s", self.repo)
            self.token_row.set_text("")
            self._set_saved_token(kept)

        tasks.run(_check_and_store, done, self.keyring, self.client, token,
                  self.api)

    def send(self, *_args):
        report, token = self.report(), self.token()
        if not (token and report.title and report.text):
            return
        typed = not self.saved_token
        self.banner.set_revealed(False)
        self._sending = True
        self.send_button.set_sensitive(False)
        self.send_button.set_label(_("Sending…"))

        def done(url, error):
            self._sending = False
            self.send_button.set_label(_("Send"))
            if error is not None:
                reason = getattr(error, "reason", github.FAILED)
                log.warning("issue not created in %s: %s", self.repo, reason)
                self.banner.set_title(_(_FAILED[reason]))
                self.banner.set_revealed(True)
                self._update()
                return
            log.info("issue created in %s", self.repo)
            if typed:
                # On its own: "Thank You" does not wait for the prompt.
                tasks.run(self.keyring.store, None, GITHUB_TOKEN, token)
            self._show_sent(url)

        tasks.run(github.create_issue, done, self.client, token, self.repo,
                  report.title, rp.body(report), rp.labels(report), self.api)

    def open_form(self, *_args):
        """GitHub's issue form in the browser. When the text had to be
        shortened, the full text is on the clipboard to paste."""
        report = self.report()
        url = rp.form_url(self.repo, report)
        if report.text and len(url) >= rp.MAX_URL - 200:
            Gdk.Display.get_default().get_clipboard().set(report.text)
        self.opener(self.get_root(), url)
        self.close()

    def _on_open_page(self, _widget, url):
        self.opener(self.get_root(), url)

    def _show_sent(self, url):
        self.issue_url = url
        button = Gtk.Button(label=_("View Issue"), halign=Gtk.Align.CENTER)
        button.add_css_class("pill")
        button.connect("clicked", weakly(self._on_open_page), url)
        page = Adw.StatusPage(icon_name="emblem-ok-symbolic",
                              title=_("Thank You"),
                              description=_("The issue is on GitHub."),
                              child=button)
        self.toolbar.set_content(page)
        self.toolbar.set_reveal_bottom_bars(False)


# In a worker

def _forget(keyring):
    """The token that is still there afterwards, or None."""
    keyring.clear(GITHUB_TOKEN)
    return keyring.lookup(GITHUB_TOKEN)


def _check_and_store(keyring, client, token, api):
    """Keep a token GitHub accepts; what the keyring then gives."""
    github.check_token(client, token, api)
    keyring.store(GITHUB_TOKEN, token)
    return keyring.lookup(GITHUB_TOKEN)
