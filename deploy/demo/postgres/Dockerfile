# Demo-only PostgreSQL 16 + pgvector (deploy/demo/compose.demo.yml).
# The pinned upstream image (by tag AND index digest) plus the Debian 13
# security/point updates published after that digest, as deploy/clamav does
# with apk. Without them the pinned image fails the unchanged release gate
# (stale libssl3t64/openssl, libc6, libgnutls30t64, perl, krb5, zlib1g, ...,
# High/Critical with a fix available). Distro packages are upgraded and the
# server program is rebuilt without XML and JIT (below); entrypoint, user switching and paths are upstream's. The exact result is
# recorded by the built image's ID. The self-hosted production stack uses this
# image too (docs/operations/production-selfhosted.md, section 4).
#
#   docker build --tag packly-demo-postgres deploy/demo/postgres
FROM pgvector/pgvector:0.8.1-pg16-trixie@sha256:1e4956185a7fd9306a41ee759a7b4329c4faf9a2bb91a1d01437310c97002433 AS packages
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*

# The server program without XML and JIT. Packly uses neither, both carry
# findings that Debian 13 has no fix for (libxml2, libLLVM), and no privilege
# can turn the XML parser off. Built from the signed source package of the
# exact version installed above, with Debian's patches and its own configure
# options except the ones named here (runstatedir: only Debian's newer autoconf
# knows it). Only bin/postgres is taken from it;
# initdb, psql, the contrib modules and pgvector stay the packaged ones.
FROM packages AS server
RUN sed 's/^deb /deb-src /' /etc/apt/sources.list.d/pgdg.list > /etc/apt/sources.list.d/pgdg-src.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends bison dpkg-dev flex g++ gcc gettext make \
      libicu-dev libkrb5-dev libldap-dev liblz4-dev libpam0g-dev libreadline-dev libssl-dev \
      libsystemd-dev libzstd-dev perl pkg-config systemtap-sdt-dev uuid-dev zlib1g-dev
WORKDIR /build
RUN set -eu; version="$(dpkg-query -W -f '${source:Version}' postgresql-16)"; \
    apt-get source "postgresql-16=$version"; cd postgresql-16-*/; \
    eval "set -- $(/usr/lib/postgresql/16/bin/pg_config --configure)"; \
    for option do shift; case "$option" in \
      --with-libxml|--with-libxslt|--with-llvm|LLVM_CONFIG=*|CLANG=*) ;; \
      --with-tcl|--with-perl|--with-python|--with-selinux|--enable-tap-tests|--runstatedir=*) ;; \
      *) set -- "$@" "$option" ;; \
    esac; done; \
    ./configure -q "$@"; make -s -C src/backend generated-headers >/dev/null; \
    for part in port common backend; do make -s -C src/$part -j"$(nproc)" >/dev/null; done; \
    strip --strip-unneeded src/backend/postgres; \
    test "$(src/backend/postgres --version)" = "$(/usr/lib/postgresql/16/bin/postgres --version)"; \
    install -m 0755 src/backend/postgres /postgres

FROM packages
COPY --from=server --chown=root:root /postgres /usr/lib/postgresql/16/bin/postgres
# Tools and libraries the server never uses, with High or Critical findings
# that Debian 13 has no fixed version for, so `apt-get upgrade` cannot help
# (security/image-triage.toml): perl, GnuPG, mount, SQLite, and what only XML
# and JIT needed. PostgreSQL's own programs come first in PATH, because the
# /usr/bin wrappers of postgresql-client-common are perl scripts. Nothing is
# installed after this; anything that comes back fails the build. Of openssl
# only the program goes: its package owns /usr/lib/ssl, the certificate links.
ENV PATH=/usr/lib/postgresql/16/bin:$PATH
RUN lib=/usr/lib/postgresql/16/lib \
 && rm -rf "$lib"/llvmjit.so "$lib"/llvmjit_types.bc "$lib"/bitcode "$lib"/pgxml.so \
      /usr/share/postgresql/16/extension/xml2* \
 && dpkg --purge --force-depends --force-remove-essential --force-remove-protected \
      libxml2 libxslt1.1 libllvm19 libz3-4 \
      util-linux mount bsdutils login liblastlog2-2 libmount1 libsmartcols1 \
      libblkid1 libsqlite3-0 ncurses-bin \
      gnupg gnupg-l10n gnupg-utils dirmngr gpg gpg-agent gpgconf gpgsm \
      gpg-wks-client gpg-wks-server perl perl-modules-5.40 libperl5.40 \
 && dpkg --purge --force-depends --force-remove-essential --force-remove-protected perl-base \
 && rm /usr/bin/openssl \
 && for tool in perl mount nsenter infocmp gpg openssl; do ! command -v "$tool" || exit 1; done \
 && ! find / -xdev \( -name 'libxml2*' -o -name 'libxslt*' -o -name 'libLLVM*' \) -name '*.so*' | grep . \
 && for file in /usr/lib/postgresql/16/bin/* "$lib"/*.so; do \
      ! ldd "$file" 2>&1 | grep 'not found' || { echo "$file" >&2; exit 1; }; done \
 && postgres --version && psql --version && pg_dump --version && initdb --version
