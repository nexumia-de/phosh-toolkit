#!/usr/bin/env bash
# Pushes the release commit at HEAD to the release branch, replacing what
# an earlier run pushed there, but never somebody's edits
# (docs/releases.md, "Release pull request").
#
# Usage: push-release-branch.sh BASE BRANCH
#   BASE    the default branch
#   BRANCH  the release branch, e.g. release/v0.2.0
#
# Environment: GITHUB_REPOSITORY, GH_TOKEN (contents read). Runs in a
# checkout whose origin accepts the push.
# Exit status: 0 pushed, 3 left alone because of manual edits.
set -euo pipefail

base=$1
branch=$2

tip=$(git ls-remote origin "refs/heads/$branch" | cut -f1)
if [[ -n $tip ]]; then
  # Commits by another author than the one of this run. Merges do not
  # count: "Update branch" makes one, and the new commit is up to date.
  author=$(git log -1 --format=%ae)
  authors=$(gh api "repos/$GITHUB_REPOSITORY/compare/$base...$tip" \
    --jq '.commits[] | select((.parents | length) == 1) | .commit.author.email')
  while read -r email; do
    [[ -n $email && $email != "$author" ]] || continue
    echo "::warning::$branch has manual edits and was left as it is. Merge its pull request, or delete the branch to have it written anew."
    exit 3
  done <<<"$authors"
fi
# The lease refuses the push when somebody pushed since the check; an
# empty one when the branch has appeared since.
git push -q --force-with-lease="refs/heads/$branch:$tip" origin "HEAD:refs/heads/$branch"
