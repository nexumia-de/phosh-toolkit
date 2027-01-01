#!/usr/bin/env bash
# Fails a tag run of the Flatpak workflow whose commit is not on the
# default branch: a release ships only what was merged
# (docs/flatpak-workflow.md, "Release channels").
#
# Environment: GITHUB_REPOSITORY, GITHUB_SHA, GITHUB_REF_NAME (set by
# GitHub), DEFAULT_BRANCH, GH_TOKEN (contents read).
set -euo pipefail

# Asked from the API: the checkout is shallow. "behind" or "identical":
# the commit is an ancestor of the branch or its head.
status=$(gh api "repos/$GITHUB_REPOSITORY/compare/$DEFAULT_BRANCH...$GITHUB_SHA?per_page=1" --jq .status)
case $status in
  behind | identical)
    echo "check-release-commit: $GITHUB_SHA is on $DEFAULT_BRANCH."
    ;;
  *)
    echo "::error::Tag $GITHUB_REF_NAME points at $GITHUB_SHA, which is not on $DEFAULT_BRANCH (${status:-no answer}); only merged commits are released."
    exit 1
    ;;
esac
