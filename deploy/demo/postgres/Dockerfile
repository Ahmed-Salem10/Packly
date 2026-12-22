# Demo-only PostgreSQL 16 + pgvector (deploy/demo/compose.demo.yml).
# The pinned upstream image (by tag AND index digest) plus the Debian 13
# security/point updates published after that digest, as deploy/clamav does
# with apk. Without them the pinned image fails the unchanged release gate
# (stale libssl3t64/openssl, libc6, libgnutls30t64, perl, krb5, zlib1g, ...,
# High/Critical with a fix available). Only distro packages are upgraded;
# entrypoint, user switching and paths are upstream's. The exact result is
# recorded by the built image's ID. The self-hosted production stack uses this
# image too (docs/operations/production-selfhosted.md, section 4).
#
#   docker build --tag packly-demo-postgres deploy/demo/postgres
FROM pgvector/pgvector:0.8.1-pg16-trixie@sha256:1e4956185a7fd9306a41ee759a7b4329c4faf9a2bb91a1d01437310c97002433
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*
# Tools the server never runs, with High or Critical findings that Debian 13
# has no fixed version for, so `apt-get upgrade` cannot help
# (security/image-triage.toml): perl, GnuPG, mount and SQLite. PostgreSQL's
# own programs come first in PATH, because the /usr/bin wrappers of
# postgresql-client-common are perl scripts. Nothing is installed after this;
# a tool that comes back fails the build.
ENV PATH=/usr/lib/postgresql/16/bin:$PATH
RUN dpkg --purge --force-depends --force-remove-essential --force-remove-protected \
      util-linux mount bsdutils login liblastlog2-2 libmount1 libsmartcols1 \
      libblkid1 libsqlite3-0 ncurses-bin \
      gnupg gnupg-l10n gnupg-utils dirmngr gpg gpg-agent gpgconf gpgsm \
      gpg-wks-client gpg-wks-server perl perl-modules-5.40 libperl5.40 \
 && dpkg --purge --force-depends --force-remove-essential --force-remove-protected perl-base \
 && for tool in perl mount nsenter infocmp gpg; do ! command -v "$tool" || exit 1; done \
 && postgres --version && psql --version && pg_dump --version && initdb --version
