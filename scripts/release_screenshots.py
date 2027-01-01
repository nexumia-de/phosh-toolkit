"""The screenshots of a release: which ones there are and taking them
with screenshot.sh (docs/releases.md, docs/screenshot-testing.md).
Standard library only."""
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from release_config import ReleaseError

# Every shot is taken at these sizes and colour schemes. Phone: the Phosh
# logical resolution at scale 2, like the phone's screen.
SIZES = {"phone": (360, 720, 2), "desktop": (1000, 700, 1)}
SCHEMES = ("light", "dark")
# Only these go into the metainfo: a store that ignores the screenshot
# environment would show every dark screenshot as a duplicate. The dark
# ones are still taken, for review and as release assets.
LISTED = (("phone", "light"), ("desktop", "light"))
SCREENSHOT_SH = Path(__file__).resolve().parent / "screenshot.sh"
# Tries per screenshot before the build fails (run_shot).
SHOT_ATTEMPTS = 3


def shot_file(shot, size, scheme):
    return f"{shot['name']}-{size}-{scheme}.png"


def variants(quick=False):
    """The (size, scheme) pairs every shot is taken in. Quick: only the
    first one, enough to see that the app starts and every shot's actions
    work (pull requests, docs/flatpak-workflow.md)."""
    pairs = [(size, scheme) for size in SIZES for scheme in SCHEMES]
    return pairs[:1] if quick else pairs


def take_screenshots(config, out, command, quick=False):
    out.mkdir(parents=True, exist_ok=True)
    taken = []
    for shot in config.shots:
        for size, scheme in variants(quick):
            width, height, scale = SIZES[size]
            path = out / shot_file(shot, size, scheme)
            args = [str(SCREENSHOT_SH), "-o", str(path), "-W", str(width),
                    "-H", str(height), "-s", str(scale), "-c", scheme,
                    "-d", str(shot.get("delay", config.shot_delay))]
            for key, value in config.shot_env.items():
                args += ["-e", f"{key}={value}"]
            for path_ in config.shot_expose:
                args += ["-F", path_]
            for action in shot.get("actions", []):
                args += ["-a", action]
            print(f"{path.name}: {shot['caption']}", flush=True)
            run_shot(args + ["--"] + command)
            taken.append(path)
    return taken


def run_shot(args, attempts=SHOT_ATTEMPTS, run=subprocess.run):
    """Take one screenshot, again when it fails: gtk4-broadwayd aborts
    now and then (docs/screenshot-testing.md, known limits), and one lost
    shot must not fail a release build. The last failure is raised."""
    for attempt in range(1, attempts + 1):
        try:
            run(args, check=True)
            return attempt
        except subprocess.CalledProcessError:
            if attempt == attempts:
                raise
            print(f"Screenshot failed (attempt {attempt} of {attempts}), trying again.",
                  flush=True)


def check_listed(metainfo_text, out):
    """Every screenshot the metainfo lists must have been taken."""
    root = ET.fromstring(metainfo_text)
    missing = [url for url in (i.text.strip() for i in root.iterfind(
               "screenshots/screenshot/image")) if not (out / url.rsplit("/", 1)[-1]).is_file()]
    if missing:
        raise ReleaseError("the metainfo lists screenshots that were not taken "
                           "(update release.toml or the metainfo):\n  "
                           + "\n  ".join(missing))
