#!/usr/bin/env bash
# Phase 7.1D-1: scan built images and write their SBOMs. Read-only: nothing
# is pushed, signed or attested. The same script runs in CI (the "Release dry
# run" job) and locally:
#
#   packly/scripts/scan_images.sh OUT_DIR api=packly-api:ci web=packly-web:ci backup=packly-backup:ci
#
# For every NAME=IMAGE: `docker save` to OUT_DIR/NAME.tar, then Syft writes
# OUT_DIR/sbom-NAME.spdx.json and Grype writes OUT_DIR/grype-NAME.json (and
# its exit code). Both scanners are digest-pinned, run as non-root, without
# the Docker socket, on the saved archive mounted read-only. Grype runs
# WITHOUT --fail-on: the threshold is applied by check_vulnerabilities.py
# (`image` mode) with the reviewed ignores and the triage of the findings that
# have no fix, and any scanner error fails closed. For images about to run,
# set PACKLY_RELEASE_GATE: `1` for production, `review` for the invite-only
# review site. A finding still `pending` in security/image-triage.toml then
# fails too, and with `1` also one that was accepted for review only. The
# result is printed and kept in OUT_DIR/gate.txt. Exit status: the gate's
# (0 pass, 1 policy failure, 2 audit error).
set -euo pipefail

GRYPE="anchore/grype:v0.124.0-nonroot@sha256:1f1dad752e12491125b49047ad830c58b511b9a1346111d9136e91b52ff71da2"
SYFT="anchore/syft:v1.58.0-nonroot@sha256:e258954f12e1f99f91598657cd627decaee153708d4a35c4bfebfbac08e2f805"

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
out="${1:?usage: scan_images.sh OUT_DIR NAME=IMAGE...}"
shift
[ "$#" -gt 0 ] || { echo "no images given" >&2; exit 2; }
mkdir -p "$out"
rm -f "$out/gate.txt"   # an interrupted scan must not leave an older result
out="$(cd "$out" && pwd)"
mount="$out"
# Git Bash on Windows: Docker Desktop needs a Windows path for the bind mount.
if command -v cygpath >/dev/null 2>&1; then mount="$(cygpath -m "$out")"; fi
# Grype downloads its vulnerability database on each run (no cache volume:
# a fresh volume would be root-owned and the scanner runs as non-root).

gate_args=()
for pair in "$@"; do
  name="${pair%%=*}"
  image="${pair#*=}"
  [[ "$name" =~ ^[a-z][a-z0-9-]{0,30}$ && -n "$image" && "$image" != "$pair" ]] \
    || { echo "bad argument: $pair (NAME=IMAGE)" >&2; exit 2; }
  docker save --output "$out/$name.tar" "$image"
  chmod 0644 "$out/$name.tar"
  MSYS_NO_PATHCONV=1 docker run --rm --network bridge \
    --mount "type=bind,source=$mount,target=/scan,readonly" \
    "$SYFT" "docker-archive:/scan/$name.tar" -o spdx-json \
    > "$out/sbom-$name.spdx.json"
  set +e
  MSYS_NO_PATHCONV=1 docker run --rm \
    --mount "type=bind,source=$mount,target=/scan,readonly" \
    "$GRYPE" "docker-archive:/scan/$name.tar" -o json \
    > "$out/grype-$name.json"
  code=$?
  set -e
  echo "$code" > "$out/grype-$name.exit"
  rm -f "$out/$name.tar"
  gate_args+=(--report "$name=$out/grype-$name.json" --exit "$name=$code")
done

release=()
case "${PACKLY_RELEASE_GATE:-}" in
  "") ;;
  1) release=(--release production) ;;
  review) release=(--release review) ;;
  *) echo "PACKLY_RELEASE_GATE must be 1, review or unset" >&2; exit 2 ;;
esac
summary=()
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then summary=(--summary "$GITHUB_STEP_SUMMARY"); fi
"${PYTHON:-python3}" "$repo/packly/scripts/check_vulnerabilities.py" image \
  "${gate_args[@]}" \
  --ignores "$repo/security/vulnerability-ignores.toml" \
  --triage "$repo/security/image-triage.toml" \
  "${release[@]}" "${summary[@]}" | tee "$out/gate.txt"
