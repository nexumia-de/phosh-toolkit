#!/usr/bin/env bash
# Fails a job of a reusable workflow whose caller does not pin the
# toolkit (docs/decisions/toolkit-version-pins.md): "uses:" on a branch
# such as @main, or a "toolkit-ref" that names other scripts than the
# workflow's own commit.
#
# Environment, from the job context of the reusable workflow:
#   WORKFLOW_REF         job.workflow_ref
#   WORKFLOW_SHA         job.workflow_sha
#   WORKFLOW_REPOSITORY  job.workflow_repository
#   TOOLKIT_REF          inputs.toolkit-ref
#   GITHUB_REPOSITORY    the caller (set by GitHub)
#
# The toolkit calling its own workflow (self-test) has nothing to pin.
# Without the context values (GitHub Enterprise Server, a renamed
# property) it warns and passes: it must not stop every app's CI.
set -euo pipefail

if [[ -z ${WORKFLOW_REF:-} || -z ${WORKFLOW_SHA:-} || -z ${WORKFLOW_REPOSITORY:-} ]]; then
  echo "::warning::check-pin: the job context names no workflow ref, sha or repository; the caller's pin was not checked."
  exit 0
fi
if [[ $WORKFLOW_REPOSITORY == "${GITHUB_REPOSITORY:-}" ]]; then
  echo "check-pin: the toolkit's own run; nothing to check."
  exit 0
fi

pin="pin \"uses:\" to the commit of a toolkit tag (docs/toolkit-usage.md, \"Pinning the toolkit\")"
failed=0
ref=${WORKFLOW_REF##*@}
case $ref in
  refs/heads/* | main | master)
    echo "::error::The workflow is called on the branch ${ref#refs/heads/}; $pin."
    failed=1
    ;;
esac
if [[ -n ${TOOLKIT_REF:-} && $TOOLKIT_REF != "${WORKFLOW_SHA:-}" ]]; then
  echo "::error::toolkit-ref $TOOLKIT_REF is not the commit of the workflow (${WORKFLOW_SHA:-unknown}); remove the input."
  failed=1
fi
if ((failed == 0)); then
  if [[ $ref =~ ^[0-9a-f]{40}$ || $ref == refs/tags/* ]]; then
    echo "check-pin: $WORKFLOW_REF is pinned."
  else
    echo "::warning::check-pin: ref \"$ref\" of $WORKFLOW_REF is not recognised; the pin was not checked."
  fi
fi
exit "$failed"
