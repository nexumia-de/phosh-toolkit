"""needs_webkit: the mark of tests that start a web view. The reason names
what is missing; only the last one may skip in scripts/check.sh,
and not in CI (tests/skip_guard.py)."""
import os
import shutil

import pytest

from phosh_toolkit import proxy_login, testing


def _missing():
    if not proxy_login.available():
        return "WebKitGTK 6 is missing"
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return "no display"
    if shutil.which("bwrap") is None:
        return "bubblewrap is missing"
    if not testing.webkit_sandbox_works():
        return "no user namespaces here"
    return ""


_reason = _missing()
needs_webkit = pytest.mark.skipif(bool(_reason), reason=_reason)
