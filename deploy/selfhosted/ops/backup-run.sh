#!/usr/bin/env bash
# One backup run of the self-hosted production stack
# (docs/operations/production-selfhosted.md, "Scheduled backups").
#
# Run as root by packly-backup.service, started by its timer. It:
#   1. runs `python -m packly.cli.backup` in the compose `backup` service,
#      in a NEW empty work directory (the CLI refuses a non-empty one);
#   2. bounds the run with an outer timeout, a backstop for the CLI's own
#      watchdog (default 4 h, provisional);
#   3. exit 0 (restorable): removes this run's LOCAL plaintext staging copy
#      (the restic snapshot holds the data, and the CLI has already checked
#      the stored manifest), CONFIRMS it is gone, then pings
#      PACKLY_BACKUP_PING_URL if set (a dead-man's switch alerts when the
#      ping stops). Only "$PACKLY_BACKUP_WORK_DIR/run-<UTC timestamp>" is
#      ever removed: never a symbolic link, never outside the work directory;
#   4. exit 2 (findings), 1 (failed) or a timeout: pings
#      "$PACKLY_BACKUP_PING_URL/fail" if set, KEEPS the staging copy for
#      diagnosis, and exits non-zero so systemd marks the unit failed.
#
# Exit status: 0 restorable and staging removed; 1 not restorable, or a
# configuration error before the backup ran; 3 restorable, but the plaintext
# staging copy could not be removed or confirmed gone (pings ".../fail").
#
# It never runs `restic forget` or `prune` and never deletes anything in
# the repository. Retention (FD-C2) is a separate, approved operation.
#
# Trust (runbook section 0): root runs this script and hands the compose
# files to Docker, so all of them must be root-controlled. Before anything
# else it refuses to run unless
#   * this script, the release's deploy/ tree, and every directory above
#     them are owned by root (or by the user running it, for tests) and not
#     writable by group or others; a world-writable directory passes only
#     when sticky and root-owned (/tmp); the deploy/ tree holds no symbolic
#     links;
#   * the directory holding the release link (/opt/packly) is just as
#     trusted, so the link cannot be repointed;
#   * PACKLY_ENV_FILE, and the backup env file it names, pass the same check
#     and give group and others no access at all (they hold secrets).
# The installed copy lives under /opt/packly/releases/<commit>, never in a
# user's checkout.
#
# Configuration (environment: EnvironmentFile=/opt/packly/env/ops.env):
#   PACKLY_RELEASE_DIR       optional; default /opt/packly/current, the
#                            root-owned release (a link to releases/<commit>)
#   PACKLY_ENV_FILE          the production env file (--env-file)
#   PACKLY_BACKUP_WORK_DIR   absolute host path mounted at /backup (the SAME
#                            value as in PACKLY_ENV_FILE); must exist
#   PACKLY_COMPOSE_PROJECT   optional; default "packly" (compose.prod.yml's name).
#                            It must be the running stack's project: the job
#                            joins that project's networks and files volume.
#   PACKLY_BACKUP_TIMEOUT    optional, seconds; default 16200 (4 h 30 min)
#   PACKLY_BACKUP_PING_URL   optional dead-man's-switch URL (no secret in logs)
set -euo pipefail

# ── Trust guard ───────────────────────────────────────────────────────────
euid="$(id -u)"
untrusted() {
  echo "backup-run: UNTRUSTED: $1" >&2
  echo "backup-run: root runs and reads only root-owned files that group and others cannot write (docs/operations/production-selfhosted.md, section 0)" >&2
  exit 1
}
trusted_inode() {  # PATH [sticky_ok]
  local owner mode
  owner="$(stat -c %u -- "$1" 2>/dev/null)" || return 1
  mode="$(stat -c %a -- "$1" 2>/dev/null)" || return 1
  [ "$owner" = 0 ] || [ "$owner" = "$euid" ] || return 1
  (( (8#$mode & 8#022) == 0 )) && return 0
  [ "${2:-}" = sticky_ok ] && [ -d "$1" ] && [ "$owner" = 0 ] && (( (8#$mode & 8#1000) != 0 ))
}
trusted_parents() {  # PATH: prints the first untrusted directory above PATH
  local dir
  dir="$(cd -P -- "$(dirname -- "$1")" 2>/dev/null && pwd)" || { echo "above $1"; return 1; }
  while :; do
    trusted_inode "$dir" sticky_ok || { echo "$dir"; return 1; }
    [ "$dir" = / ] && return 0
    dir="$(dirname -- "$dir")"
  done
}
require_trusted() {  # PATH...: exists, not a link, trusted, trusted parents
  local path bad
  for path in "$@"; do
    { [ -e "$path" ] && [ ! -L "$path" ]; } || untrusted "$path is missing or a symbolic link"
    trusted_inode "$path" || untrusted "$path (owner uid $(stat -c %u -- "$path"), mode $(stat -c %a -- "$path"))"
    bad="$(trusted_parents "$path")" || untrusted "directory $bad"
  done
}
require_trusted_tree() {  # DIR: and everything below it
  local bad
  require_trusted "$1"
  bad="$(find "$1" \( -type l -o \( ! -uid 0 ! -uid "$euid" \) -o -perm /022 \) -print -quit)" ||
    untrusted "$1 cannot be fully read"
  [ -z "$bad" ] || untrusted "$bad (a symbolic link, foreign owner, or group/other-writable)"
}
require_private() {  # FILE: trusted, and no access for group or others
  require_trusted "$1"
  (( (8#$(stat -c %a -- "$1") & 8#077) == 0 )) || untrusted "$1 is readable by group or others (expected 0600)"
}

require_trusted "$(readlink -f -- "${BASH_SOURCE[0]}")"
: "${PACKLY_ENV_FILE:?PACKLY_ENV_FILE is required}"
release_link="${PACKLY_RELEASE_DIR:-/opt/packly/current}"
bad="$(trusted_parents "$release_link")" || untrusted "directory $bad"
release="$(cd -P -- "$release_link" 2>/dev/null && pwd)" || {
  echo "backup-run: release $release_link is not a directory" >&2; exit 1; }
require_trusted_tree "$release/deploy"
require_private "$PACKLY_ENV_FILE"
backup_env="$(sed -n 's/^PACKLY_BACKUP_ENV_FILE=//p' "$PACKLY_ENV_FILE" | tail -n 1)"
# Compose prefers a variable from the environment over the env file: check both.
[ -z "$backup_env" ] || require_private "$backup_env"
[ -z "${PACKLY_BACKUP_ENV_FILE:-}" ] || require_private "$PACKLY_BACKUP_ENV_FILE"
# ──────────────────────────────────────────────────────────────────────────

: "${PACKLY_BACKUP_WORK_DIR:?PACKLY_BACKUP_WORK_DIR is required}"
project="${PACKLY_COMPOSE_PROJECT:-packly}"
timeout_s="${PACKLY_BACKUP_TIMEOUT:-16200}"
ping_url="${PACKLY_BACKUP_PING_URL:-}"

# The work directory: absolute, no "." or ".." components, an existing
# directory, and not "/" once symbolic links are resolved.
case "$PACKLY_BACKUP_WORK_DIR" in
  /*) ;;
  *) echo "backup-run: PACKLY_BACKUP_WORK_DIR must be an absolute path" >&2; exit 1 ;;
esac
case "/$PACKLY_BACKUP_WORK_DIR/" in
  */./*|*/../*) echo "backup-run: PACKLY_BACKUP_WORK_DIR must not contain . or .." >&2; exit 1 ;;
esac
if [ ! -d "$PACKLY_BACKUP_WORK_DIR" ]; then
  echo "backup-run: PACKLY_BACKUP_WORK_DIR is not an existing directory" >&2; exit 1
fi
work_dir="$(cd -P -- "$PACKLY_BACKUP_WORK_DIR" && pwd)" || work_dir=""
case "$work_dir" in
  *[!/]*) ;;  # anything but "", "/" or "//" (bash keeps a leading "//")
  *) echo "backup-run: refusing PACKLY_BACKUP_WORK_DIR=/" >&2; exit 1 ;;
esac

run="run-$(date -u +%Y%m%dT%H%M%SZ)"
case "$run" in
  run-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z) ;;
  *) echo "backup-run: unexpected run name" >&2; exit 1 ;;
esac
host_dir="$work_dir/$run"
if [ -e "$host_dir" ] || [ -L "$host_dir" ]; then
  echo "backup-run: $host_dir already exists; refusing to reuse it" >&2; exit 1
fi
compose=(docker compose -p "$project"
  -f "$release/deploy/compose.prod.yml"
  -f "$release/deploy/selfhosted/compose.datastores.yml"
  --env-file "$PACKLY_ENV_FILE" --profile backup)

ping() {
  [ -n "$ping_url" ] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null "$1" || echo "backup-run: ping failed" >&2
}

echo "backup-run: start $run"
set +e
# --no-deps: never start a stopped datastore implicitly (e.g. during a restore).
timeout --signal=TERM --kill-after=120 "$timeout_s" \
  "${compose[@]}" run --rm --no-deps --no-TTY backup \
  packly.cli.backup --work-dir "/backup/$run"
code=$?
set -e

if [ "$code" -eq 124 ] || [ "$code" -eq 137 ]; then
  echo "backup-run: TIMEOUT after ${timeout_s}s; stopping the backup container" >&2
  docker ps -q --filter "label=com.docker.compose.project=$project" \
    --filter label=com.docker.compose.oneoff=True \
    --filter label=com.docker.compose.service=backup | xargs -r docker stop >/dev/null
fi

cleanup_failed() {
  echo "backup-run: restorable, but CLEANUP FAILED: $1" >&2
  echo "backup-run: plaintext staging data may remain; remove it by hand after checking" >&2
  ping "$ping_url/fail"
  exit 3
}

if [ "$code" -eq 0 ]; then
  # Only this run's own staging directory, only after a restorable result.
  if [ -L "$host_dir" ]; then
    cleanup_failed "$host_dir is a symbolic link (not followed, not removed)"
  fi
  if [ ! -d "$host_dir" ]; then
    cleanup_failed "$host_dir not found on this host: PACKLY_BACKUP_WORK_DIR must be the directory mounted at /backup"
  fi
  parent="$(cd -P -- "$host_dir/.." && pwd)" || parent=""
  if [ "$parent" != "$work_dir" ]; then
    cleanup_failed "$host_dir is not directly inside $work_dir"
  fi
  rm -rf --one-file-system -- "$host_dir" || true
  if [ -e "$host_dir" ] || [ -L "$host_dir" ]; then
    cleanup_failed "$host_dir still exists after removal"
  fi
  echo "backup-run: restorable; local staging copy $host_dir removed (confirmed)"
  ping "$ping_url"
  exit 0
fi

if [ -d "$host_dir" ]; then
  echo "backup-run: NOT restorable (exit $code); staging kept at $host_dir" >&2
else
  echo "backup-run: NOT restorable (exit $code); it failed before staging" >&2
fi
ping "$ping_url/fail"
exit 1
