#!/usr/bin/env bash
# Tries restic against a THROWAWAY S3-compatible bucket, before any decision
# about lock rules on the real one (docs/operations/production-selfhosted.md,
# section 6.1). Never point it at the production bucket: it deletes.
#
#   s3-repository-test.sh plain       ENV_FILE   no lock rules set
#   s3-repository-test.sh locked      ENV_FILE   after setting the rules, empty bucket
#   s3-repository-test.sh maintenance ENV_FILE   after removing the rules again
#
# ENV_FILE (mode 0600) holds RESTIC_REPOSITORY=s3:https://<endpoint>/<bucket>,
# AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and AWS_DEFAULT_REGION for a bucket
# whose name contains "test". The credential reaches the container through
# --env-file: it is never printed or put on a command line. The throwaway
# repository's password is generated next to ENV_FILE.
#
# Needs docker and the backup image (PACKLY_BACKUP_IMAGE, default
# packly-backup:ci). Exit status: 0 all as expected, 1 not, 2 could not run.
set -uo pipefail
mode="${1:-}"; env_file="${2:-}"; image="${PACKLY_BACKUP_IMAGE:-packly-backup:ci}"
case "$mode" in plain|locked|maintenance) ;; *) echo "usage: $0 plain|locked|maintenance ENV_FILE" >&2; exit 2 ;; esac
[ -r "$env_file" ] || { echo "cannot read ENV_FILE" >&2; exit 2; }
repository="$(sed -n 's/^RESTIC_REPOSITORY=//p' "$env_file" | tail -n 1 | tr -d '\r')"
bucket="${repository#s3:https://}"; bucket="${bucket#*/}"; bucket="${bucket%/}"
case "$repository" in s3:https://?*/?*) ;; *) echo "RESTIC_REPOSITORY must be s3:https://<endpoint>/<bucket>" >&2; exit 2 ;; esac
case "$bucket" in */*) echo "use the whole bucket: lock rules match from its root" >&2; exit 2 ;; *test*) ;;
  *) echo "refusing: the bucket name must contain 'test'" >&2; exit 2 ;; esac
password="$env_file.restic-password"
[ -s "$password" ] || (umask 077; openssl rand -hex 32 > "$password") || exit 2
problems=0
verify_target() {  # before EVERY command: still the same bucket, still a test bucket
  [ "$(sed -n 's/^RESTIC_REPOSITORY=//p' "$env_file" | tr -d '\r')" = "$repository" ] &&
    case "${repository##*/}" in *test*) true ;; *) false ;; esac
}
run() {  # a shell command inside the backup image, as root of a throwaway container
  verify_target || { echo "TARGET CHANGED: stopping" >&2; kill -TERM $$; exit 2; }
  MSYS_NO_PATHCONV=1 docker run --rm -i --user 0 --cap-drop ALL --security-opt no-new-privileges \
    --env-file "$env_file" -e "RESTIC_PASSWORD_COMMAND=cat /tmp/password" ${PACKLY_TEST_DOCKER_ARGS:-} \
    --entrypoint sh "$image" -c 'umask 077; cat > /tmp/password; '"$1" < "$password"
}
expect() {  # DESCRIPTION ok|refused COMMAND
  local out code
  out="$(run "$3" 2>&1)"; code=$?
  if { [ "$2" = ok ] && [ $code -eq 0 ]; } || { [ "$2" = refused ] && [ $code -ne 0 ]; }; then echo "ok   $1"
  else echo "FAIL $1 (exit $code)"; printf '%s\n' "$out" | tail -n 5 | sed 's/^/     /'; problems=$((problems + 1)); fi
}
data='mkdir -p /tmp/d && i=0; while [ $i -lt 40 ]; do head -c 60000 /dev/urandom > /tmp/d/$i; i=$((i+1)); done; (cd /tmp/d && sha256sum * > /tmp/sums && mv /tmp/sums sums); '
restore='restic -q --no-cache restore latest --tag BATCH --target /tmp/r && cd "$(dirname "$(find /tmp/r -name sums)")" && sha256sum -c --quiet sums'
count='[ "$(restic -q --no-cache snapshots --json | python -c "import json, sys; print(len(json.load(sys.stdin)))")" = N ]'

if [ "$mode" != maintenance ]; then
  expect "initialize an empty repository" ok 'restic -q --no-cache init'
  expect "a second initialization is refused" refused 'restic -q --no-cache init'
  for batch in one two; do expect "backup $batch" ok "$data restic -q --no-cache backup --tag $batch /tmp/d"; done
  expect "list both snapshots" ok "${count/N/2}"
  expect "restore, compared file by file" ok "${restore/BATCH/one}"
  expect "check, reading all data" ok 'restic -q --no-cache check --read-data'
  expect "no lock file is left behind" ok '[ -z "$(restic -q --no-cache --no-lock list locks)" ]'
fi
if [ "$mode" = locked ]; then
  expect "forget and prune are refused" refused 'restic -q --no-cache forget --prune --keep-last 1 --group-by ""'
  expect "both snapshots are still there" ok "${count/N/2}"
  expect "restore still works" ok "${restore/BATCH/two}"
  expect "check, reading all data, still passes" ok 'restic -q --no-cache check --read-data'
  expect "a backup still works after that" ok "$data restic -q --no-cache backup --tag three /tmp/d"
else
  expect "forget and prune (maintenance)" ok 'restic -q --no-cache forget --prune --keep-last 1 --group-by ""'
  expect "one snapshot is left" ok "${count/N/1}"
  expect "check, reading all data, after the prune" ok 'restic -q --no-cache check --read-data'
fi
[ "$problems" -eq 0 ] && { echo "$mode: all as expected"; exit 0; }
echo "$mode: $problems PROBLEM(S)"; exit 1
