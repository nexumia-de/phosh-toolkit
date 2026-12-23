#!/usr/bin/env bash
# Publish the commit flatpak-external-data-checker made (--commit-only) as
# a pull request (update-check.yml, job "publish"). The bundle comes from
# the job that ran the checker and is treated as untrusted data.
#
# Where the repository does not let GitHub Actions open pull requests (a
# setting only its admins can change), an issue names the pushed branch
# instead, one per base branch and manifest.
#
# Environment: BUNDLE (git bundle file), BASE (base branch), BASE_SHA
# (commit the checker started from), MANIFEST, GITHUB_REPOSITORY,
# GH_TOKEN (contents and pull requests write; GITHUB_TOKEN also issues
# write), RUN_URL. Runs in a checkout of BASE_SHA.
set -euo pipefail

fail() {
    echo "::error::$*"
    exit 1
}

git fetch -q "$BUNDLE" HEAD
commit=$(git rev-parse FETCH_HEAD)
[[ $(git rev-list --parents -n 1 "$commit") == "$commit $BASE_SHA" ]] ||
    fail "Expected exactly one commit on top of $BASE_SHA."

# Only the manifest's own files and submodule pins.
python3 -I "$(dirname "$0")/check_update.py" "$BASE_SHA" "$commit" "$MANIFEST"

# Same branch name as the checker's own: it follows from the content, so
# the same update is never proposed twice.
tree=$(git rev-parse "$commit^{tree}")
branch=update-$BASE-${tree:0:7}
repo=$GITHUB_REPOSITORY

# As the checker does: an open or merged pull request for this content, or
# one a maintainer closed, means it was proposed already; one the bot
# closed itself as superseded does not.
prs=$(gh api -X GET "repos/$repo/pulls" -f state=all -f "base=$BASE" \
    -f "head=${repo%%/*}:$branch" \
    --jq '.[] | "\(.number) \(.state) \(.merged_at != null) \(.user.login) \(.html_url)"')
existing=
while read -r number state merged opener url; do
    [[ -n $number ]] || continue
    if [[ $state == closed && $merged == false ]]; then
        closer=$(gh api "repos/$repo/issues/$number" --jq '.closed_by.login // empty')
        [[ $closer != "$opener" ]] || continue
    fi
    existing=$url
    break
done <<<"$prs"
if [[ -n $existing ]]; then
    echo "::notice::Pull request exists already: $existing"
    exit 0
fi

# The token reaches git through the environment, not through arguments.
# shellcheck disable=SC2016
helper='!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f'
remote_git() {
    git -c credential.helper= -c "credential.helper=$helper" "$@"
}

remote=$(remote_git ls-remote origin "refs/heads/$branch" | cut -f1)
if [[ -z $remote ]]; then
    # The empty lease refuses to overwrite a branch created meanwhile.
    remote_git push -q "--force-with-lease=refs/heads/$branch:" origin \
        "$commit:refs/heads/$branch"
else
    # Left by a run that could not open the pull request.
    remote_git fetch -q origin "refs/heads/$branch"
    [[ $(git rev-parse "FETCH_HEAD^{tree}") == "$tree" ]] ||
        fail "Branch $branch exists with other content; not overwriting it."
fi

title=$(git log -1 --format=%s "$commit")
body=$(git log -1 --format=%b "$commit")
body="${body:-$title}

---

Created by [flatpak-external-data-checker](https://github.com/flathub-infra/flatpak-external-data-checker) ([run log]($RUN_URL))."

# Ask for the pull request in an issue. A newer update moves the open issue
# on; one closed by somebody else is not repeated for the same content.
open_issue() {
    local marker="<!-- update-check: $BASE $MANIFEST -->"
    local bot='github-actions[bot]' issues known number text url
    issues=$(gh api -X GET "repos/$repo/issues" -f state=all \
        -f "creator=$bot" -f per_page=100 |
        jq --arg marker "$marker" '[.[] | select(.pull_request == null
            and ((.body // "") | contains($marker)))]')
    known=$(jq -r --arg branch "\`$branch\`" --arg bot "$bot" 'map(select(
        (.body | contains($branch))
        and (.state == "open" or .closed_by.login != $bot)))
        | .[0].number // empty' <<<"$issues")
    if [[ -n $known ]]; then
        echo "::warning::No pull request for $branch; issue #$known has asked for it."
        return
    fi

    text="GitHub Actions may not open pull requests in this repository, so this update waits on the branch \`$branch\`.

Open a pull request from it into \`$BASE\` that closes this issue: [compare](${GITHUB_SERVER_URL:-https://github.com}/$repo/compare/$BASE...$branch?expand=1). CI runs on it, because it is not opened by GitHub Actions. Older \`update-$BASE-*\` branches without a pull request are superseded and can be deleted.

To get these pull requests directly, see [Setting up an app](https://github.com/nexumia-de/phosh-toolkit/blob/main/docs/dependency-updates.md#setting-up-an-app), steps 4 and 5.

## The update

$body

$marker"
    number=$(jq -r 'map(select(.state == "open")) | .[0].number // empty' <<<"$issues")
    if [[ -n $number ]]; then
        url=$(gh api -X PATCH "repos/$repo/issues/$number" \
            -f "title=Open the update pull request: $title" -f "body=$text" --jq .html_url)
    else
        url=$(gh api "repos/$repo/issues" \
            -f "title=Open the update pull request: $title" -f "body=$text" --jq .html_url)
    fi
    echo "::warning::GitHub Actions may not open pull requests here; asked for it in $url"
}

refusal=$(mktemp)
trap 'rm -f "$refusal"' EXIT
if ! created=$(gh api "repos/$repo/pulls" -f "title=$title" -f "body=$body" \
    -f "head=$branch" -f "base=$BASE" \
    --jq '"\(.number) \(.user.login) \(.html_url)"' 2>"$refusal"); then
    cat "$refusal" >&2
    grep -q 'GitHub Actions is not permitted to create' "$refusal" || exit 1
    open_issue
    exit 0
fi
read -r number author url <<<"$created"
echo "::notice::Opened $url"

# Close older update pull requests that only the bot committed to: the
# checker (the identity update-check.yml gives it) or the token's user.
gh api --paginate "repos/$repo/pulls?state=open&base=$BASE&per_page=100" \
    --jq ".[] | select(.number != $number and .user.login == \"$author\"
        and .head.repo.full_name == \"$repo\") | \"\(.number) \(.head.ref)\"" |
    while read -r old ref; do
        [[ $ref =~ ^update-(.*)-[0-9a-f]{7}$ && ${BASH_REMATCH[1]} == "$BASE" ]] ||
            continue
        foreign=$(gh api --paginate "repos/$repo/pulls/$old/commits?per_page=100" \
            --jq ".[] | select(.author.login != \"$author\"
                and .author.login != \"github-actions[bot]\") | .sha")
        [[ -z $foreign ]] || continue
        gh api "repos/$repo/issues/$old/comments" -f "body=Superseded by #$number." >/dev/null
        gh api -X PATCH "repos/$repo/pulls/$old" -f state=closed >/dev/null
        echo "::notice::Closed superseded pull request #$old"
    done
