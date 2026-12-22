#!/usr/bin/env bash
# Minimal host and container checks for the self-hosted production stack
# (docs/operations/production-selfhosted.md, "Scheduled backups and alerting"). Not a
# monitoring platform: one pass, a readable report, exit 1 on any problem.
# Run as root by packly-hostcheck.service, started by its timer.
#
# Checks:
#   * disk use of / and of Docker's data root below PACKLY_DISK_MAX_PCT (80);
#   * MemAvailable above PACKLY_MEM_MIN_PCT (10) of MemTotal;
#   * every service of the compose project is running, none is unhealthy,
#     and none was OOM-killed;
#   * the private CA's server certificates (PACKLY_TLS_DIR) are valid for at
#     least PACKLY_CERT_MIN_DAYS (30) more days.
# Public HTTPS and its Let's Encrypt certificate are watched by the external
# uptime monitor, not here.
#
# On success it pings PACKLY_HOSTCHECK_PING_URL if set; on failure
# "$PACKLY_HOSTCHECK_PING_URL/fail". It changes nothing on the host.
set -uo pipefail

# Trust (runbook section 0): root runs this script, so it refuses to run
# unless it and every directory above it are owned by root (or by the user
# running it, for tests) and not writable by group or others (a sticky,
# root-owned directory such as /tmp passes). Install it from a root-owned
# release under /opt/packly/releases/<commit>, never from a user's checkout.
euid="$(id -u)"
trusted_inode() {  # PATH [sticky_ok]
  local owner mode
  owner="$(stat -c %u -- "$1" 2>/dev/null)" || return 1
  mode="$(stat -c %a -- "$1" 2>/dev/null)" || return 1
  [ "$owner" = 0 ] || [ "$owner" = "$euid" ] || return 1
  (( (8#$mode & 8#022) == 0 )) && return 0
  [ "${2:-}" = sticky_ok ] && [ -d "$1" ] && [ "$owner" = 0 ] && (( (8#$mode & 8#1000) != 0 ))
}
self="$(readlink -f -- "${BASH_SOURCE[0]}")"
dir="$self"
trusted_inode "$self" || { echo "host-check: UNTRUSTED: $self (must be root-owned, not group/other-writable)" >&2; exit 1; }
while [ "$dir" != / ]; do
  dir="$(dirname -- "$dir")"
  trusted_inode "$dir" sticky_ok || { echo "host-check: UNTRUSTED: directory $dir" >&2; exit 1; }
done

project="${PACKLY_COMPOSE_PROJECT:-packly}"
services="${PACKLY_SERVICES:-web api worker clamav postgres redis backup-proxy}"
disk_max="${PACKLY_DISK_MAX_PCT:-80}"
mem_min="${PACKLY_MEM_MIN_PCT:-10}"
cert_days="${PACKLY_CERT_MIN_DAYS:-30}"
tls_dir="${PACKLY_TLS_DIR:-}"
ping_url="${PACKLY_HOSTCHECK_PING_URL:-}"
problems=0

fail() { echo "FAIL: $*"; problems=$((problems + 1)); }
ok() { echo "ok:   $*"; }

docker_root="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)"
is_int() { case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac; }

for path in / "$docker_root"; do
  # POSIX df: the use percentage is the second-to-last field (the file system
  # name, first, may contain spaces).
  used="$(df -P "$path" 2>/dev/null | awk 'NR==2 {v=$(NF-1); sub("%", "", v); print v}')"
  if ! is_int "$used" || [ "$used" -gt 100 ]; then fail "disk $path: cannot read its usage"
  elif [ "$used" -ge "$disk_max" ]; then fail "disk $path ${used}% used (max ${disk_max}%)"
  else ok "disk $path ${used}% used"; fi
done

total="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null)"
avail="$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo 2>/dev/null)"
if ! is_int "$total" || ! is_int "$avail" || [ "$total" -eq 0 ]; then
  fail "memory: cannot read MemTotal/MemAvailable from /proc/meminfo"
else
  pct=$((avail * 100 / total))
  if [ "$pct" -lt "$mem_min" ]; then fail "memory available ${pct}% (min ${mem_min}%)"
  else ok "memory available ${pct}%"; fi
fi

for service in $services; do
  ids="$(docker ps -aq --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.service=$service" \
    --filter "label=com.docker.compose.oneoff=False")"
  if [ -z "$ids" ]; then fail "$service: no container"; continue; fi
  for id in $ids; do
    read -r status health oom < <(docker inspect -f \
      '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.State.OOMKilled}}' "$id")
    if [ "$status" != "running" ]; then fail "$service: $status"
    elif [ "$health" = "unhealthy" ]; then fail "$service: unhealthy"
    elif [ "$oom" = "true" ]; then fail "$service: OOM-killed"
    else ok "$service: $status ($health)"; fi
  done
done

if [ -n "$tls_dir" ]; then
  for cert in "$tls_dir"/postgres/postgres.crt "$tls_dir"/redis/redis.crt; do
    if [ ! -f "$cert" ]; then fail "missing $cert"
    elif ! openssl x509 -checkend $((cert_days * 86400)) -noout -in "$cert" >/dev/null; then
      fail "$cert expires within ${cert_days} days ($(openssl x509 -enddate -noout -in "$cert"))"
    else ok "$(basename "$cert") valid for more than ${cert_days} days"; fi
  done
fi

if [ -n "$ping_url" ]; then
  target="$ping_url"; [ "$problems" -gt 0 ] && target="$ping_url/fail"
  curl -fsS -m 10 --retry 3 -o /dev/null "$target" || echo "host-check: ping failed"
fi
[ "$problems" -eq 0 ] && exit 0 || exit 1
