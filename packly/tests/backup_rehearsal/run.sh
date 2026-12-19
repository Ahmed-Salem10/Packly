#!/usr/bin/env bash
# Phase 7.1C-2: run the backup and restore rehearsal tests in a throwaway
# container. From the repository root:   packly/tests/backup_rehearsal/run.sh [pytest args]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../../.." && pwd)"
# Git Bash on Windows: Docker Desktop needs a Windows path for the bind mount.
if command -v cygpath >/dev/null 2>&1; then repo="$(cygpath -m "$repo")"; fi
image="${PACKLY_REHEARSAL_IMAGE:-packly-backup-rehearsal:local}"
restic_image="${PACKLY_REHEARSAL_RESTIC_IMAGE:-packly-backup-rehearsal-restic:local}"
# The production restic build (packly/Dockerfile, stage restic-build).
docker build --quiet --target restic-build --tag "$restic_image" "$here/../.." >/dev/null
docker build --quiet --build-context "restic=docker-image://$restic_image" \
  --tag "$image" "$here" >/dev/null
name="packly-t28-rehearsal-$(od -An -N5 -tx1 /dev/urandom | tr -d ' \n')"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
MSYS_NO_PATHCONV=1 docker run --name "$name" \
  --mount "type=bind,source=$repo,target=/repo,readonly" \
  "$image" "$@"
