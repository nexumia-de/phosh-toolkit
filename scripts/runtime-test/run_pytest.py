"""pytest as test-in-runtime.sh starts it inside the Flatpak: like
"python3 -m pytest", and it says which phosh_toolkit the tests used.

With TEST_IN_RUNTIME_TOOLKIT (the lib/ of --toolkit) the package is
imported before pytest reads the app's "pythonpath", which would put the
app's own toolkit folder first; the run fails when another one was used.
"""

import os
import sys

import pytest

# As "python3 -m pytest": the app's folder, not this file's.
sys.path[0] = os.getcwd()

wanted = os.environ.get("TEST_IN_RUNTIME_TOOLKIT")
if wanted:
    import phosh_toolkit  # noqa: F401

status = int(pytest.main(sys.argv[1:]))

package = sys.modules.get("phosh_toolkit")
used = os.path.dirname(os.path.realpath(package.__file__)) if package else None
print(f"test-in-runtime: phosh_toolkit from {used or 'nowhere (not imported)'}")
if wanted and used != os.path.realpath(os.path.join(wanted, "phosh_toolkit")):
    print(f"test-in-runtime: not the toolkit of --toolkit ({wanted})", file=sys.stderr)
    status = status or 1
sys.exit(status)
