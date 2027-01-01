"""The manifest for a Flathub submission, derived from an app's own
(docs/flathub.md). Called by `release.py flathub-manifest`. Standard
library only."""
import json

from release_config import NotApplicable


def flathub_manifest(manifest, url, tag, commit):
    """The manifest Flathub builds (docs/flathub.md): the app's own
    module, the last one, built from the git tag instead of the local
    checkout (its `type: dir` sources). x-checker-data lets Flathub's
    update bot propose the next tag."""
    manifest = json.loads(json.dumps(manifest))
    app = manifest["modules"][-1]
    sources = app.get("sources", [])
    local = [s for s in sources if isinstance(s, dict) and s.get("type") == "dir"]
    if not local:
        raise NotApplicable("the app module builds from no `type: dir` source, "
                            "so there is no Flathub manifest to derive")
    git = {"type": "git", "url": url, "tag": tag, "commit": commit,
           "x-checker-data": {"type": "git", "tag-pattern": r"^v([\d.]+)$"}}
    # The first local source becomes the git source, further ones go.
    app["sources"] = [git if s is local[0] else s for s in sources
                      if not (isinstance(s, dict) and s.get("type") == "dir")
                      or s is local[0]]
    return manifest
