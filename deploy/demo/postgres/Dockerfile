# Demo-only PostgreSQL 16 + pgvector (deploy/demo/compose.demo.yml).
# The pinned upstream image (by tag AND index digest) plus the Debian 13
# security/point updates published after that digest, as deploy/clamav does
# with apk. Without them the pinned image fails the unchanged release gate
# (stale libssl3t64/openssl, libc6, libgnutls30t64, perl, krb5, zlib1g, ...,
# High/Critical with a fix available). Only distro packages are upgraded;
# entrypoint, user switching and paths are upstream's. The exact result is
# recorded by the built image's ID.
#
#   docker build --tag packly-demo-postgres deploy/demo/postgres
FROM pgvector/pgvector:0.8.1-pg16-trixie@sha256:1e4956185a7fd9306a41ee759a7b4329c4faf9a2bb91a1d01437310c97002433
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*
