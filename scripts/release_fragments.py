"""Changelog fragments of an app, `changelog.d/<slug>.<type>.md`: reading
and checking them (docs/releases.md). Standard library only."""
import fnmatch
import re

from release_config import ReleaseError

# Fragment types in the order they are listed; a feature bumps the minor
# version, everything else the patch version.
TYPES = ("feature", "improvement", "fix")
FRAGMENT = re.compile(r"[a-z0-9][a-z0-9._-]*\.(%s)\.md" % "|".join(TYPES))
# Files in the fragment directory that are not fragments.
IGNORED = {"README.md", ".gitkeep"}
# Longest entry in characters: one sentence that reads quickly in the
# app's What's New dialog on a phone.
MAX_ENTRY = 120
# A pull request that changes only these needs no fragment.
EXEMPT = ("docs/*", "tests/*", ".github/*", "*.md", "LICENSES/*",
          "REUSE.toml", ".gitignore", "release.toml")


def fragments(config):
    """[(path, type, [entries])] in listing order; raises ReleaseError for
    files that are not valid fragments."""
    if not config.fragments.is_dir():
        return []
    found, errors = [], []
    for path in sorted(config.fragments.iterdir()):
        if path.name in IGNORED:
            continue
        match = FRAGMENT.fullmatch(path.name)
        if not match:
            errors.append(f"{path.name}: name it <slug>.<{'|'.join(TYPES)}>.md")
            continue
        # Paragraphs (separated by blank lines) are entries; lines of one
        # paragraph are joined.
        text = path.read_text(encoding="utf-8").strip()
        entries = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text)
                   if p.strip()]
        if not entries:
            errors.append(f"{path.name}: empty")
            continue
        found.append((path, match[1], entries))
    if errors:
        raise ReleaseError("invalid changelog fragments in "
                           f"{config.fragments.name}/:\n  " + "\n  ".join(errors))
    return sorted(found, key=lambda f: (TYPES.index(f[1]), f[0].name))


def needs_fragment(changed, fragment_dir):
    """True if a pull request that changed these paths needs a fragment.
    Paths are relative to the release.toml's directory; those outside it
    ("../...") belong to another part of the repository."""
    prefix = fragment_dir.rstrip("/") + "/"
    return any(not path.startswith(prefix) and not path.startswith("../")
               and not any(fnmatch.fnmatch(path, g) for g in EXEMPT)
               for path in changed)


def too_long(config, found):
    """One line per entry longer than MAX_ENTRY."""
    return [f"{config.fragments.name}/{path.name}: {len(entry)} characters: "
            f"{entry[:40]}…"
            for path, _, entries in found for entry in entries
            if len(entry) > MAX_ENTRY]
