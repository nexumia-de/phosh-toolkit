#!/usr/bin/env bash
# Publish the commit flatpak-external-data-checker made (--commit-only) as
# a pull request (update-check.yml, job "publish"). The bundle comes from
# the job that ran the checker and is treated as untrusted data.
#
# Environment: BUNDLE (git bundle file), BASE (base branch), BASE_SHA
# (commit the checker started from), GITHUB_REPOSITORY, GH_TOKEN (contents
# and pull requests write), RUN_URL. Runs in a checkout of BASE_SHA.
set -euo pipefail

fail() {
    echo "::error::$*"
    exit 1
}

git fetch -q "$BUNDLE" HEAD
commit=$(git rev-parse FETCH_HEAD)
[[ $(git rev-list --parents -n 1 "$commit") == "$commit $BASE_SHA" ]] ||
    fail "Expected exactly one commit on top of $BASE_SHA."

# Only changes to existing files and submodule pins: nothing under
# .github/ (workflows run with the repository's secrets), no new,
# deleted or retyped files, no new submodule URL.
count=0
while IFS= read -r -d '' meta && IFS= read -r -d '' path; do
    read -r old new _ _ status <<<"$meta"
    old=${old#:}
    [[ $status == M && $old == "$new" && $new =~ ^(100644|100755|160000)$ ]] ||
        fail "Refusing to publish: unexpected change ($status $old $new) to $path"
    [[ $path != .github/* && $path != .gitmodules ]] ||
        fail "Refusing to publish a change to $path"
    count=$((count + 1))
done < <(git diff --raw -z --no-renames "$BASE_SHA" "$commit")
((count > 0)) || fail "The commit changes nothing."

# Same branch name as the checker's own: it follows from the content, so
# the same update is never proposed twice.
tree=$(git rev-parse "$commit^{tree}")
branch=update-$BASE-${tree:0:7}
repo=$GITHUB_REPOSITORY

existing=$(gh api -X GET "repos/$repo/pulls" -f state=all -f "base=$BASE" \
    -f "head=${repo%%/*}:$branch" --jq '.[0].html_url // empty')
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

created=$(gh api "repos/$repo/pulls" -f "title=$title" -f "body=$body" \
    -f "head=$branch" -f "base=$BASE" --jq '"\(.number) \(.user.login) \(.html_url)"')
read -r number author url <<<"$created"
echo "::notice::Opened $url"

# Close older update pull requests that only this author committed to.
gh api --paginate "repos/$repo/pulls?state=open&base=$BASE&per_page=100" \
    --jq ".[] | select(.number != $number and .user.login == \"$author\"
        and .head.repo.full_name == \"$repo\") | \"\(.number) \(.head.ref)\"" |
    while read -r old ref; do
        [[ $ref =~ ^update-(.*)-[0-9a-f]{7}$ && ${BASH_REMATCH[1]} == "$BASE" ]] ||
            continue
        foreign=$(gh api --paginate "repos/$repo/pulls/$old/commits?per_page=100" \
            --jq ".[] | select(.author.login != \"$author\") | .sha")
        [[ -z $foreign ]] || continue
        gh api "repos/$repo/issues/$old/comments" -f "body=Superseded by #$number." >/dev/null
        gh api -X PATCH "repos/$repo/pulls/$old" -f state=closed >/dev/null
        echo "::notice::Closed superseded pull request #$old"
    done
