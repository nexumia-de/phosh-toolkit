"""Create a GitHub issue with the user's own token, or check the token
(REST API). Blocking: call from a worker (tasks.run). No GTK."""
import json

from phosh_toolkit import http

API = "https://api.github.com"

# Why sending failed, for the dialog's message.
NO_ACCESS = "no-access"      # token rejected, or it may not write issues
OFFLINE = "offline"          # no connection to GitHub
FAILED = "failed"            # anything else

# Classic token scopes that may open issues in a public repository.
ISSUE_SCOPES = {"public_repo", "repo"}


class SendError(Exception):
    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def _call(client, token, method, url, body=None):
    headers = {"Authorization": f"Bearer {token}",
               "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    try:
        return client.request(method, url, headers=headers, body=body)
    except http.HttpError as e:
        if e.kind == http.AUTH or e.status in (403, 404):
            raise SendError(NO_ACCESS, str(e)) from None
        if e.kind in (http.NETWORK, http.TLS):
            raise SendError(OFFLINE, str(e)) from None
        raise SendError(FAILED, str(e)) from None


def check_token(client, token, api=API):
    """Ask GitHub who the token belongs to; raises SendError when GitHub
    does not accept it, or when it is a classic token without a scope
    that may open issues (GitHub lists a classic token's scopes in
    X-OAuth-Scopes; fine-grained tokens have no such header). Creates
    nothing."""
    response = _call(client, token, "GET", f"{api}/user")
    scopes = next((value for name, value in response.headers.items()
                   if name.lower() == "x-oauth-scopes"), None)
    if scopes is not None and not ISSUE_SCOPES & {
            scope.strip() for scope in scopes.split(",")}:
        raise SendError(NO_ACCESS, f"token scopes: {scopes or 'none'}")


def create_issue(client, token, repo, title, body, labels, api=API):
    """Open an issue in `repo` ("owner/name"); returns its web address.
    GitHub ignores the labels when the token's user may not set them."""
    payload = json.dumps({"title": title, "body": body,
                          "labels": list(labels)}).encode()
    response = _call(client, token, "POST", f"{api}/repos/{repo}/issues",
                     payload)
    try:
        return json.loads(response.body)["html_url"]
    except (ValueError, KeyError, TypeError):
        raise SendError(FAILED, "Unexpected answer from GitHub") from None
