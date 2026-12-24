#!/usr/bin/env bash
# Copy rendered files to today's staging release. GitHub sometimes answers 502 for a moment: Mutual Chapter's finished Short
# never reached YouTube on 23 Dec 2026 because one such answer ended the job before the Publish step. So every step is tried
# up to five times; a lasting failure still fails the job.
# Usage: stage_release.sh <file>...   (needs GH_TOKEN and GITHUB_REPOSITORY)
set -uo pipefail
tag="staging-$(TZ=Africa/Johannesburg date +%F)"
pause="${STAGE_PAUSE:-15}"

stage() {
  gh release view "$tag" -R "$GITHUB_REPOSITORY" >/dev/null 2>&1 \
    || gh release create "$tag" -R "$GITHUB_REPOSITORY" --prerelease --title "$tag" --notes "Staged media" \
    || gh release view "$tag" -R "$GITHUB_REPOSITORY" >/dev/null || return 1   # another job may have just made it
  gh release upload "$tag" -R "$GITHUB_REPOSITORY" --clobber "$@"
}

for try in 1 2 3 4 5; do
  if stage "$@"; then exit 0; fi
  echo "::warning::Staging to $tag failed (try $try of 5)"
  if [ "$try" -lt 5 ]; then sleep $((pause * try)); fi
done
echo "::error::Could not stage the files to $tag after 5 tries"
exit 1
