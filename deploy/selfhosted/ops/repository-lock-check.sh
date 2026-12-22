#!/usr/bin/env bash
# Shows whether the nightly credential can delete or overwrite backups in an
# S3-compatible restic repository (docs/operations/production-selfhosted.md,
# section 6.1). Run after the first backup and BEFORE the timers, as root:
#
#   bash /opt/packly/current/deploy/selfhosted/ops/repository-lock-check.sh
#
# For one real object under each of config, keys/, data/, index/ and
# snapshots/ it tries to overwrite it and to delete it. It is built not to harm
# the repository even if a rule is missing: nothing is attempted before the
# copy just read is proven complete (restic names an object after its SHA-256;
# `config` is read twice), the overwrite sends those same bytes, and a deleted
# object is uploaded again, with retries, also when the script is interrupted.
# If that fails, the script stops at once and keeps the copy. Under locks/,
# where restic must delete its own files, it creates and deletes a probe.
#
# "Refused" means an explicit refusal: 403 AccessDenied or 409
# ObjectLockedByBucketPolicy. Anything else (a rate limit, a bad signature, a
# server or connection error) proves nothing and is reported as inconclusive,
# never as protection.
#
# Every request stays inside the repository's bucket. The credential is read
# from the backup env file and passed to curl on standard input: never on a
# command line, never printed. A personal curl configuration is ignored.
#
# Exit status: 0 everything as required; 1 something is not, or is
# inconclusive; 2 could not run.
set -uo pipefail

env_file="${1:-/opt/packly/env/backup.env}"
value() { sed -n "s/^$1=//p" "$env_file" | tail -n 1 | tr -d '\r'; }  # Windows line endings
[ -r "$env_file" ] || { echo "lock-check: cannot read $env_file" >&2; exit 2; }
repository="$(value RESTIC_REPOSITORY)"
case "$repository" in
  s3:https://?*/?*) base="${repository#s3:}"; base="${base%/}" ;;
  *) echo "lock-check: RESTIC_REPOSITORY is not s3:https://<endpoint>/<bucket>" >&2; exit 2 ;;
esac
access="$(value AWS_ACCESS_KEY_ID)"; secret="$(value AWS_SECRET_ACCESS_KEY)"
region="$(value AWS_DEFAULT_REGION)"; region="${region:-us-east-1}"
[ -n "$access" ] && [ -n "$secret" ] || { echo "lock-check: no S3 credential in $env_file" >&2; exit 2; }
hostpart="${base#https://}"; endpoint="https://${hostpart%%/*}"; path="${hostpart#*/}"
bucket="${path%%/*}"
# A caller that must not hit any other bucket names the one it means.
[ -z "${PACKLY_LOCK_CHECK_BUCKET:-}" ] || [ "$bucket" = "$PACKLY_LOCK_CHECK_BUCKET" ] || {
  echo "lock-check: the repository is not in bucket $PACKLY_LOCK_CHECK_BUCKET: nothing was sent" >&2; exit 2; }
prefix="${path#"$bucket"}"; prefix="${prefix#/}"; prefix="${prefix:+$prefix/}"
ca=(); [ -z "${PACKLY_LOCK_CHECK_CACERT:-}" ] || ca=(--cacert "$PACKLY_LOCK_CHECK_CACERT")
delay="${PACKLY_LOCK_CHECK_DELAY:-3}"   # seconds before the first retry; doubled each time

# On disk, so that a copy that must be kept survives a reboot. The copies are
# encrypted repository objects, in a directory only this user can enter.
tmp=/var/tmp; [ -w "$tmp" ] || tmp="${TMPDIR:-/tmp}"
work="$(mktemp -d "$tmp/packly-lock-check.XXXXXX")" || exit 2
pending=""         # an object that a DELETE may have removed and that is not proven back
probe_pending=""   # the locks/ probe, until it is proven gone
keep=""            # set when $work holds the only copy of an object

s3() {  # METHOD URL [curl options]: prints the HTTP status, 000 if the request failed; the body is in $work/body
  local method="$1" url="$2" status; shift 2
  case "$method $url" in
    "GET $endpoint/$bucket?list-type=2&"*|*" $endpoint/$bucket/$prefix"?*) ;;
    *) echo 000; return ;;   # outside the repository: not sent
  esac
  rm -f "$work/body"   # never mistake an older answer for this one
  # -q comes first: no ~/.curlrc.
  status="$(printf 'user = "%s:%s"\n' "$access" "$secret" |
    curl -q -sS -K - --aws-sigv4 "aws:amz:$region:s3" -H 'x-amz-content-sha256: UNSIGNED-PAYLOAD' \
      -m 120 "${ca[@]}" -X "$method" -o "$work/body" -w '%{http_code}' "$@" "$url")" || status=000
  printf '%s' "$status"
}
reason() { sed -n 's/.*<Code>\([A-Za-z]*\)<\/Code>.*/\1/p' "$work/body" 2>/dev/null | head -n 1; }
verdict() {  # STATUS REASON
  case "$1 $2" in
    "403 AccessDenied"|"409 ObjectLockedByBucketPolicy") echo refused ;;
    2??\ *) echo accepted ;;
    *) echo inconclusive ;;
  esac
}
first_key() {  # PREFIX: one existing object's key
  local query="list-type=2&max-keys=1&prefix=$(printf '%s' "$prefix$1" | sed 's#/#%2F#g')"
  [ "$(s3 GET "$endpoint/$bucket?$query")" = 200 ] || return 1
  sed -n 's/.*<Key>\([^<]*\)<\/Key>.*/\1/p' "$work/body" | head -n 1
}
fetch() { [ "$(s3 GET "$endpoint/$bucket/$1")" = 200 ] && [ -s "$work/body" ]; }
unchanged() { fetch "$1" && cmp -s "$work/body" "$work/copy"; }
# -T fails if the file cannot be read; --data-binary could send nothing instead.
upload() { s3 PUT "$endpoint/$bucket/$1" -T "$work/$2" -H 'Content-Type: application/octet-stream'; }
put_back() {  # KEY: upload the copy and read it back, up to five times
  local attempt wait="$delay"
  for attempt in 1 2 3 4 5; do
    upload "$1" copy >/dev/null
    unchanged "$1" && return 0
    [ "$attempt" = 5 ] || { sleep "$wait"; wait=$((wait * 2)); }
  done
  return 1
}
keep_copy() {  # KEY: put_back failed: never lose the only copy
  keep=1; pending=""
  printf '%s\n' "$1" > "$work/object-name"
  echo "FAIL could not put $1 back: do not use this repository until it is"
  echo "     its copy is kept: $work/copy (the object's name is in $work/object-name)"
}
complete_copy() {  # KEY: a proven copy of the object in $work/copy
  fetch "$1" && cp "$work/body" "$work/copy" || return 1
  if [ "$1" = "${prefix}config" ]; then unchanged "$1"
  else [ "$(sha256sum < "$work/copy" | cut -d' ' -f1)" = "${1##*/}" ]; fi
}
restic_name() {  # KEY: exactly the shape restic gives its objects
  printf '%s' "${1#"$prefix"}" |
    grep -qE '^(config|(keys|index|snapshots)/[0-9a-f]{64}|data/[0-9a-f]{2}/[0-9a-f]{64})$'
}
remove_probe() {  # up to three times; true once it is proven gone
  local attempt
  for attempt in 1 2 3; do
    s3 DELETE "$endpoint/$bucket/$probe_pending" >/dev/null
    [ "$(s3 GET "$endpoint/$bucket/$probe_pending")" = 404 ] && { probe_pending=""; return 0; }
    [ "$attempt" = 3 ] || sleep "$delay"
  done
  return 1
}
finish() {
  trap '' INT TERM HUP   # a second Ctrl-C must not stop the repair
  if [ -n "$pending" ]; then
    if put_back "$pending"; then echo "     interrupted: the object was put back"
    else keep_copy "$pending"; fi
  fi
  if [ -n "$probe_pending" ] && ! remove_probe; then echo "     the probe $probe_pending may be left: delete it by hand"; fi
  if [ -n "$keep" ]; then rm -f "$work/body" "$work/probe"; else rm -rf -- "$work"; fi
}
trap finish EXIT
trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP
problems=0
ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; problems=$((problems + 1)); }

for part in config keys/ data/ index/ snapshots/; do
  key="$(first_key "$part")"
  if [ -z "$key" ]; then
    bad "$part: no object found; initialize the repository and run one backup first"; continue
  fi
  if ! restic_name "$key"; then bad "$part: unexpected object name; nothing was tried"; continue; fi
  if ! complete_copy "$key"; then bad "$part: no complete copy could be read; nothing was tried"; continue; fi

  status="$(upload "$key" copy)"; why="$(reason)"
  case "$(verdict "$status" "$why")" in
    refused) ok "$part: overwrite refused ($status $why)" ;;
    accepted) bad "$part: overwrite NOT refused ($status)" ;;
    *) bad "$part: overwrite inconclusive ($status $why): this proves nothing" ;;
  esac

  pending="$key"
  status="$(s3 DELETE "$endpoint/$bucket/$key")"; why="$(reason)"
  result="$(verdict "$status" "$why")"
  if unchanged "$key"; then
    pending=""
    case "$result" in
      refused) ok "$part: delete refused ($status $why)" ;;
      accepted) bad "$part: delete answered $status, though the object is still there" ;;
      *) bad "$part: delete inconclusive ($status $why): this proves nothing" ;;
    esac
  else
    if [ "$result" = accepted ]; then bad "$part: delete NOT refused ($status)"
    else bad "$part: delete answered $status $why, and the object could not be read afterwards"; fi
    if put_back "$key"; then pending=""; echo "     the object was put back"
    else keep_copy "$key"; exit 1; fi
  fi
done

probe_pending="${prefix}locks/packly-lock-check-$$"
printf 'probe' > "$work/probe"
status="$(upload "$probe_pending" probe)"; why="$(reason)"
if [ "$status" != 200 ]; then
  bad "locks/: the probe was not written ($status $why): restic could not lock, or this is inconclusive"
elif remove_probe; then ok "locks/: can be written and deleted, as restic needs"
else bad "locks/: the probe could not be deleted: a rule may cover locks/ or the whole bucket, and restic would block itself"; fi

[ "$problems" -eq 0 ] && { echo "append-only holds"; exit 0; }
echo "$problems PROBLEM(S): do not schedule backups yet"
exit 1
