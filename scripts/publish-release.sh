#!/usr/bin/env bash
# Attaches what a tag build made to the GitHub Release of its tag, which
# phosh-apps reads (docs/flatpak-workflow.md, "Release channels"). Creates
# the release when nobody has made one.
#
# Usage: publish-release.sh BUNDLE-DIR
#
# From BUNDLE-DIR come the bundles (*.flatpak), the screenshots (*.png) and
# the Flathub manifest (*.json). Files of the same name in an existing
# release are replaced; its title and notes stay.
#
# Environment: GH_REPO, GH_TOKEN (contents write), TAG, PREFIX (the app's
# tag prefix, e.g. v), CONFIG (path of the app's release.toml; empty or
# missing file: none), RUNNER_TEMP.
set -euo pipefail
shopt -s nullglob

bundles=$1
files=("$bundles"/*.flatpak "$bundles"/*.png "$bundles"/*.json)
# The version without the tag prefix, which may itself hold a "-"
# (emptio-v0.1.0).
version=${TAG#"$PREFIX"}

if gh release view "$TAG" >/dev/null 2>&1; then
  gh release upload "$TAG" "${files[@]}" --clobber
  exit 0
fi

# A version with a suffix (v1.0.0-rc.1) becomes a pre-release, which
# phosh-apps does not publish.
pre=()
if [[ $version == *-* ]]; then pre=(--prerelease); fi

# The notes are the metainfo <release>, as in GNOME Software; GitHub's
# generated notes for pre-releases and apps without release.toml.
notes=(--generate-notes)
if [[ -f $CONFIG && $version != *-* ]]; then
  python3 "$(dirname "${BASH_SOURCE[0]}")/release.py" --root "$(dirname "$CONFIG")" \
    notes "$version" > "$RUNNER_TEMP/notes.md"
  notes=(--notes-file "$RUNNER_TEMP/notes.md")
fi

gh release create "$TAG" "${files[@]}" --verify-tag \
  --title "$TAG" "${notes[@]}" "${pre[@]}"
