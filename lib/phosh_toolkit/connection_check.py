"""The connection form's check: validate the addresses, load the
certificate, ask the server(s) and show the proxy's own login page when
it asks for one (phosh-toolkit docs/shared-connection.md). Called by
connection_form.ConnectionForm.check(); it uses the form's rows and
public methods only."""
from gi.repository import Adw

from phosh_toolkit import proxy_login, route, tls
from phosh_toolkit.http import (AUTH, CERTIFICATE_REQUIRED, PROXY_LOGIN,
                                HttpError, basic_auth, origin)
from phosh_toolkit.router import probe_addresses


def describe_error(error):
    """The reason a connection failed, for the form's message line."""
    if isinstance(error, HttpError):
        if error.kind == CERTIFICATE_REQUIRED:
            return "The server asks for a client certificate. Choose yours above."
        if error.kind == AUTH:
            return "Wrong user name or password"
        if error.kind == PROXY_LOGIN and error.wants_basic:
            return ("The proxy in front of the server asks for its user name "
                    "and password. Enter them under Proxy Login.")
        if error.kind == PROXY_LOGIN:
            return "The proxy in front of the server asks for its own login"
        return str(error)
    return str(error) or "Something went wrong"


def check(form, done):
    """ConnectionForm.check(): see there."""
    waits = form.unread
    inputs = _inputs(form, saved=not waits)
    if inputs is None:
        return False
    if not waits:
        _ask(form, done, *inputs)
        return True

    def read():
        inputs = _inputs(form)
        if inputs is None:
            done(None, None)
        else:
            _ask(form, done, *inputs)
    form.read().then(read)
    return True


def _inputs(form, saved=True):
    """(remote, local, certificate) from the form, or None after an error
    shown in it. Without `saved` the saved certificate is left out: it
    could not be read yet."""
    form.clear_messages()
    try:
        remote, local = form.addresses()
        certificate = form.certificate() \
            if saved or form.certificate_data is not None else None
    except route.AddressError as e:
        # addresses() checks the remote row first and marks the one
        # that failed; the local row may still carry a mark from apply().
        form.address_message(str(e), not form.remote.has_css_class("error"))
        return None
    except tls.PasswordNeeded as e:
        form.password.set_visible(True)
        form.server_message.show(str(e), form.password)
        return None
    except (tls.CertificateError, OSError) as e:
        form.server_message.show(str(e), form.cert_row)
        return None
    return remote, local, certificate


def _ask(form, done, remote, local, certificate):
    """Ask the server(s)."""
    form.password.remove_css_class("error")
    http = form.new_client()
    http.certificate = certificate
    http.certificate_hosts = (
        proxy_login.certificate_hosts(remote, form.certificate_hosts())
        | proxy_login.certificate_hosts(local))
    http.cookies = dict(form.proxy_cookies)
    user, proxy_password = form.proxy_credentials()
    if form.proxy is not None:
        form.proxy_user.remove_css_class("error")
        form.proxy_password.remove_css_class("error")
    if user and remote:
        http.proxy_auth = {origin(remote): basic_auth(user, proxy_password)}

    def probed(answers, error):
        if getattr(error, "kind", None) == PROXY_LOGIN and error.wants_basic \
                and form.proxy is not None:
            form.proxy.set_expanded(True)
            form.server_message.show(describe_error(error), form.proxy,
                                     form.proxy_user, form.proxy_password)
            done(None, None)
            return
        if getattr(error, "kind", None) == PROXY_LOGIN and \
                form.show_proxy_login(error, http, remote, local, done):
            return
        if error is not None:
            if getattr(error, "kind", None) == CERTIFICATE_REQUIRED:
                form.server_message.show(describe_error(error), form.cert_row)
            elif remote and local:
                # Both failed, or they are different servers.
                form.server_message.show(describe_error(error),
                                         form.remote, form.local)
            else:
                form.address_message(describe_error(error), not remote)
            done(None, None)
            return
        local_answer = answers.get(route.LOCAL)
        if isinstance(local_answer, HttpError) and route.REMOTE in answers:
            form.home_message.note("The local address does not answer "
                                   "from here; it is tried again at home.")
        done(answers, http)

    probe_addresses(form.probe(http), remote, local, probed)


def show_proxy_login(form, error, http, remote, local, done):
    """Show the proxy's login page; afterwards check the form again.
    False if it can't be shown."""
    server = remote or local
    push_pop = form.page_stack()
    if push_pop is None or not proxy_login.available():
        return False
    push, pop = push_pop

    state = {"signed_in": False}

    def signed_in(cookies):
        state["signed_in"] = True
        form.proxy_cookies[origin(server)] = cookies
        pop()
        if not form.check(done):
            done(None, None)

    def left(page, _):
        # Popped or replaced: the view drops the page after its
        # transition. ("hidden" comes while it is still in the view.)
        if page.get_parent() is not None:
            return
        page.disconnect(handler)
        if not state["signed_in"]:
            # Back without signing in.
            form.address_message(describe_error(error), not remote)
            done(None, None)

    # The proxy's login page says itself what it is for.
    page = proxy_login.make_page(
        server, error.url or server, http,
        lambda client, url, timeout: form.probe(client)(url, timeout),
        signed_in, form.trusted,
        certificate_hosts_extra=form.certificate_hosts())
    push(page)
    handler = page.connect("notify::parent", left)
    return True


def page_stack(form):
    """(push, pop) for a page shown where the form is: the
    Adw.PreferencesDialog's subpages when the form is in one (the
    window's pages lie behind the dialog), else the window's `nav`.
    None if there is neither."""
    dialog = form.server.get_ancestor(Adw.PreferencesDialog)
    if dialog is not None:
        return dialog.push_subpage, dialog.pop_subpage
    nav = getattr(form.window, "nav", None)
    if nav is None:
        return None
    return nav.push, nav.pop
