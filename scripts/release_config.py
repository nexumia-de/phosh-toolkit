"""An app's release.toml, as release.py and its parts read it
(docs/releases.md). Standard library only."""
import re
import tomllib
from pathlib import Path


class ReleaseError(Exception):
    pass


class NotApplicable(ReleaseError):
    """Nothing to do for this app (exit code 3)."""


class Config:
    def __init__(self, root):
        self.root = Path(root).resolve()
        path = self.root / "release.toml"
        if not path.is_file():
            raise ReleaseError(f"{path} is missing")
        with path.open("rb") as f:
            data = tomllib.load(f)
        self.metainfo = self.root / data["metainfo"]
        self.version_files = [self.root / p for p in data.get("version-files", [])]
        # Several apps in one repository tell their tags apart by the prefix
        # (e.g. "emptio-v"); one app per repository keeps "v".
        self.tag_prefix = data.get("tag-prefix", "v")
        self.fragments = self.root / data.get("fragments", "changelog.d")
        screenshots = data.get("screenshots", {})
        self.shots = screenshots.get("shot", [])
        self.shot_env = {k: self.expand(v)
                         for k, v in screenshots.get("env", {}).items()}
        self.shot_expose = [self.expand(p) for p in screenshots.get("expose", [])]
        self.shot_delay = screenshots.get("delay", 3)
        for shot in self.shots:
            if not re.fullmatch(r"[a-z0-9-]+", shot.get("name", "")):
                raise ReleaseError(f"screenshot name {shot.get('name')!r}: "
                                   "use lower-case letters, digits and '-'")
            if not shot.get("caption"):
                raise ReleaseError(f"screenshot {shot['name']} has no caption")

    def expand(self, value):
        return str(value).replace("{root}", str(self.root))
