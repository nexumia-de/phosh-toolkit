"""The <releases> and <screenshots> of an app's metainfo and the version
they give: reading them, adding a release, the notes of one
(docs/releases.md). Standard library only."""
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from release_config import ReleaseError
from release_screenshots import LISTED, shot_file


def description(entries, indent, unit):
    """<description> lines for a <release>."""
    pad = indent + unit
    lines = [f"{indent}<description>", f"{pad}<ul>"]
    lines += [f"{pad}{unit}<li>{escape(e)}</li>" for e in entries]
    lines += [f"{pad}</ul>", f"{indent}</description>"]
    return lines


def parse_version(version):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        raise ReleaseError(f"version {version!r} is not MAJOR.MINOR.PATCH")
    return tuple(int(n) for n in match.groups())


# What an app without a stable release counts as: its first release is
# 0.1.0 whatever the fragments say, and its version files hold '0.0.0'.
UNRELEASED = "0.0.0"


def latest_release(metainfo_text):
    """Newest stable release version (development releases skipped), or
    None for an app that has not been released yet."""
    root = ET.fromstring(metainfo_text)
    for release in root.findall("releases/release"):
        if release.get("type", "stable") == "stable":
            return release.get("version")
    return None


def current_version(metainfo_text):
    return latest_release(metainfo_text) or UNRELEASED


def next_version(current, found):
    if current == UNRELEASED:
        return "0.1.0"
    major, minor, patch = parse_version(current)
    if any(kind == "feature" for _, kind, _ in found):
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def _open_releases(text):
    """An empty <releases/> written out, so that a release fits in."""
    return re.sub(r"^([ \t]*)<releases\s*/>[ \t]*\n",
                  r"\1<releases>\n\1</releases>\n", text, count=1, flags=re.M)


def _releases_line(text):
    match = re.search(r"^([ \t]*)<releases>[ \t]*\n", text, re.M)
    if not match:
        raise ReleaseError("the metainfo has no <releases> element")
    # Indentation unit: from the first <release>, else two spaces.
    unit = "  "
    nested = re.match(r"([ \t]*)<release\b", text[match.end():])
    if nested and len(nested[1]) > len(match[1]):
        unit = nested[1][len(match[1]):]
    return match, unit


def insert_release(text, version, date, entries, kind="stable"):
    text = _open_releases(text)
    match, unit = _releases_line(text)
    indent = match[1] + unit
    type_ = f' type="{kind}"' if kind != "stable" else ""
    lines = [f'{indent}<release version="{escape(version)}" date="{date}"{type_}>']
    if entries:
        lines += description(entries, indent + unit, unit)
    else:
        lines += [f"{indent}{unit}<description>",
                  f"{indent}{unit * 2}<p>No user-facing changes.</p>",
                  f"{indent}{unit}</description>"]
    lines.append(f"{indent}</release>")
    return text[:match.end()] + "\n".join(lines) + "\n" + text[match.end():]


def replace_screenshots(text, shots, base_url):
    """Replace the <screenshots> element (or add it before <releases>)."""
    text = re.sub(r"^[ \t]*<screenshots>.*?</screenshots>[ \t]*\n", "", text,
                  flags=re.M | re.S)
    if not shots:
        return text
    text = _open_releases(text)
    match, unit = _releases_line(text)
    indent = match[1]
    lines = [f"{indent}<screenshots>"]
    first = True
    for shot in shots:
        for size, scheme in LISTED:
            type_ = ' type="default"' if first else ""
            first = False
            lines += [f"{indent}{unit}<screenshot{type_}>",
                      f"{indent}{unit * 2}<caption>{escape(shot['caption'])}</caption>",
                      f"{indent}{unit * 2}<image>{escape(base_url)}"
                      f"{shot_file(shot, size, scheme)}</image>",
                      f"{indent}{unit}</screenshot>"]
    lines.append(f"{indent}</screenshots>")
    return text[:match.start()] + "\n".join(lines) + "\n" + text[match.start():]


def bumped_version_file(path, old, new):
    """The text of a version file with the new version; writes nothing."""
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(r"(['\"])%s\1" % re.escape(old))
    if len(pattern.findall(text)) != 1:
        raise ReleaseError(f"{path.name}: expected exactly one quoted '{old}'")
    return pattern.sub(lambda m: m[1] + new + m[1], text)


def notes(metainfo_text, version):
    """The description of one release as Markdown."""
    root = ET.fromstring(metainfo_text)
    for release in root.findall("releases/release"):
        if release.get("version") == version:
            break
    else:
        raise ReleaseError(f"the metainfo has no <release version=\"{version}\">")
    blocks = []
    description_ = release.find("description")
    for element in [] if description_ is None else description_:
        def flat(e):
            return " ".join("".join(e.itertext()).split())
        if element.tag == "p":
            blocks.append(flat(element))
        elif element.tag in ("ul", "ol"):
            blocks.append("\n".join(f"- {flat(li)}" for li in element))
    return "\n\n".join(blocks) + "\n"
