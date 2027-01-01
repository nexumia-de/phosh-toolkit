#!/usr/bin/env bash
# Publishes the nightly bundles: attaches them to the rolling pre-release
# "nightly", which phosh-apps reads, in place of the ones it holds
# (docs/flatpak-workflow.md, "Release channels").
#
# Usage: publish-nightly.sh BUNDLE-DIR
#
# The bundles are uploaded beside the published ones, under names
# phosh-apps ignores (it reads *.flatpak), and take their places only when
# all are there: a failed upload leaves the nightly as it was. A failure
# after that is repaired by running it again.
#
# Environment: GH_REPO, GH_TOKEN (contents write), BRANCH (the default
# branch), PREFIX (the app's tag prefix, e.g. v), GITHUB_SHA,
# GITHUB_SERVER_URL, GITHUB_OUTPUT (gets published=true or false).
set -euo pipefail
shopt -s nullglob

bundles=$1
# "nightly", or "<prefix>nightly" for one app of several in a repository
# (tag prefix "emptio-v": "emptio-nightly"), which is where phosh-apps
# looks for it.
nightly=${PREFIX%v}nightly
title=Nightly
if [[ $nightly != nightly ]]; then title="Nightly (${PREFIX%-v})"; fi
notes="Nightly build of $BRANCH · ${GITHUB_SHA::7} ($GITHUB_SERVER_URL/$GH_REPO/commit/$GITHUB_SHA). Replaced by every push to $BRANCH."

head=$(gh api "repos/$GH_REPO/commits/$BRANCH" --jq .sha)
if [[ $head != "$GITHUB_SHA" ]]; then
  echo "::notice::$BRANCH moved on to ${head::7}; its own run publishes it."
  echo "published=false" >> "$GITHUB_OUTPUT"
  exit 0
fi

files=("$bundles"/*.flatpak)
if ((${#files[@]} == 0)); then
  echo "::error::No *.flatpak in $bundles; the release $nightly stays as it is."
  exit 1
fi

if ! gh release view "$nightly" >/dev/null 2>&1; then
  # gh keeps the release a draft until every file is uploaded.
  gh release create "$nightly" "${files[@]}" --target "$GITHUB_SHA" \
    --prerelease --title "$title" --notes "$notes"
  echo "published=true" >> "$GITHUB_OUTPUT"
  exit 0
fi

# 1. Upload. --clobber: an earlier run may have left the same names.
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
for file in "${files[@]}"; do
  cp "$file" "$staging/${file##*/}.next"
done
gh release upload "$nightly" "$staging"/*.next --clobber

# 2. Nothing published is touched before every new bundle is found.
assets=$(gh api "repos/$GH_REPO/releases/tags/$nightly" \
  --jq '.assets[] | "\(.id) \(.state) \(.name)"')
declare -A ids=() states=()
while read -r id state name; do
  if [[ -n $name ]]; then ids[$name]=$id states[$name]=$state; fi
done <<<"$assets"
for file in "${files[@]}"; do
  # Another state than "uploaded": GitHub got only a part of the file.
  if [[ ${states[${file##*/}.next]:-} != uploaded ]]; then
    echo "::error::${file##*/} is missing after the upload; the release $nightly stays as it is."
    exit 1
  fi
done

# 3. Swap one bundle after the other: a name can be taken only once.
for file in "${files[@]}"; do
  name=${file##*/}
  if [[ -n ${ids[$name]:-} ]]; then
    gh api -X DELETE "repos/$GH_REPO/releases/assets/${ids[$name]}" >/dev/null
  fi
  gh api -X PATCH "repos/$GH_REPO/releases/assets/${ids[$name.next]}" \
    -f name="$name" >/dev/null
  unset "ids[$name]" "ids[$name.next]"
done

# 4. What is left: bundles this build no longer makes (e.g. after an app
# id rename), which phosh-apps would go on publishing, and uploads of an
# earlier run that failed.
for id in "${ids[@]}"; do
  gh api -X DELETE "repos/$GH_REPO/releases/assets/$id" >/dev/null
done

# 5. The tag and the notes name the commit of the bundles, so they go last.
gh api -X PATCH "repos/$GH_REPO/git/refs/tags/$nightly" \
  -f sha="$GITHUB_SHA" -F force=true >/dev/null
gh release edit "$nightly" --notes "$notes"
echo "published=true" >> "$GITHUB_OUTPUT"
