"""scripts/install-lib.sh: the package as an app's Flatpak gets it."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "install-lib.sh"
PACKAGE = ROOT / "lib" / "phosh_toolkit"


def installed(prefix):
    # Where python3 keeps packages below a prefix differs between
    # distributions; the script asks python3, the test looks.
    found = [p for p in Path(prefix).rglob("phosh_toolkit") if p.is_dir()]
    assert len(found) == 1, found
    return found[0]


def run(*args):
    # python3 on PATH is the one the script asks for the directory.
    return subprocess.run([str(SCRIPT), *args], capture_output=True,
                          text=True, env={"PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin"})


def test_installs_every_module_and_nothing_else(tmp_path):
    result = run(str(tmp_path))
    assert result.returncode == 0, result.stderr
    target = installed(tmp_path)
    got = sorted(p.relative_to(target) for p in target.rglob("*") if p.is_file())
    want = sorted(p.relative_to(PACKAGE) for p in PACKAGE.rglob("*.py"))
    assert got == want and want
    assert (target / "__init__.py").read_bytes() == \
        (PACKAGE / "__init__.py").read_bytes()
    assert (target / "http.py").stat().st_mode & 0o777 == 0o644


def test_same_files_as_the_manifest_command_it_replaces(tmp_path):
    """While the package is flat, `install … lib/phosh_toolkit/*.py` of
    the apps' manifests and this script install the same."""
    assert run(str(tmp_path)).returncode == 0
    names = {p.name for p in installed(tmp_path).iterdir()}
    assert names == {p.name for p in PACKAGE.glob("*.py")}
    assert not [p for p in PACKAGE.iterdir()
                if p.is_dir() and p.name != "__pycache__"], \
        "a folder module: apps that still install *.py would miss it"


def test_refuses_more_than_one_argument(tmp_path):
    result = run(str(tmp_path), "more")
    assert result.returncode == 2 and "usage" in result.stderr
