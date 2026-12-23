# Production image for the Packly web front end (Phase 7.1B): the built
# single-page app served by Caddy, which also proxies /v1 and /healthz to the
# API and terminates TLS.
#
# Build context: the REPOSITORY ROOT (the Caddyfile lives in deploy/caddy/):
#   docker build -f frontend/Dockerfile -t packly-web .
# frontend/Dockerfile.dockerignore is an allowlist for that context.
#
# Base images are pinned by tag AND multi-platform index digest, verified from
# Docker Hub on 2026-12-18. Update the tag and the digest together.
#
# Runtime: non-root (UID 10002), listens on 8080 (HTTP, redirect only) and
# 8443 (HTTPS); the host maps 80 -> 8080 and 443 -> 8443. No capability is
# needed (the image removes the binary's cap_net_bind_service). Run with a
# read-only root file system, cap_drop ALL and no-new-privileges; /data
# (certificates, ACME account) must be a persistent volume, /config may be
# a volume or tmpfs. Nothing secret is baked in: the site address, the ACME
# contact or "internal", and the API upstream come from the environment.

# ───────────────────────── Build ─────────────────────────
FROM node:26.14.0-alpine@sha256:454d0b047f8c94058fee4e5c4c05c6ff84eb61989321c334cbb6f343f295a9eb AS build

WORKDIR /build
# Dependencies first (cached layer); install scripts never run.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/index.html frontend/vite.config.ts frontend/tsconfig.json \
     frontend/tsconfig.app.json frontend/tsconfig.node.json ./
COPY frontend/public ./public
COPY frontend/src ./src
RUN npm run build

# ───────────────────────── Caddy (patched toolchain) ─────────────────────────
# Caddy v2.11.9 from its verified module source, built like the official
# release (module path "caddy", the release's own cmd/caddy/main.go, tags
# nobadger,nomysql,nopgx, -trimpath, CGO off, stripped) but with Go 1.27.5,
# fixed golang.org/x/net and klauspost/compress, and smallstep/certificates
# 0.31.0 (deploy/caddy/build/go.mod; Phase 7.1D-1). The latter replaces
# go-jose/v3, which has no release without GHSA-mgcc-cww5-fp2q, by the fixed
# go-jose/v4; the build fails if v3 is linked again.
# The official 2.11.9 binary (Go 1.27.3, x/net 0.60.0) carries
# GO-2026-7051, reachable through the TLS server name. Every module hash is
# pinned by go.sum and checked against sum.golang.org; the build fails if the
# Caddy version or the x/net version differs. Return to the official binary
# once a Caddy release ships these fixes.
FROM golang:1.27.5-bookworm@sha256:d4287285014a0f2664e06158c254c19ac707abbdc2120e66cf6a5b6b6d29ed8f AS caddy-build
ENV GOTOOLCHAIN=local \
    GOFLAGS=-mod=readonly \
    GOPROXY=https://proxy.golang.org \
    GOSUMDB=sum.golang.org \
    CGO_ENABLED=0 \
    GOOS=linux \
    GOARCH=amd64
WORKDIR /src
COPY deploy/caddy/build/go.mod deploy/caddy/build/go.sum ./
RUN go mod download \
    && go mod verify \
    && cp "$(go env GOMODCACHE)/github.com/caddyserver/caddy/v2@v2.11.9/cmd/caddy/main.go" ./main.go \
    && go build -trimpath -tags nobadger,nomysql,nopgx -ldflags="-s -w" -o /caddy . \
    && /caddy version | grep -qx 'v2.11.9 h1:bhZtcRKQOq0fuLvEgCdPYvUxXyGn9kzjG4lh2332DTE=' \
    && go version -m /caddy | grep -q 'golang.org/x/net[[:space:]]*v0.65.0' \
    && go version -m /caddy | grep -q 'go-jose/go-jose/v4[[:space:]]*v4.1.9' \
    && ! go version -m /caddy | grep -q 'go-jose/go-jose/v3'

# ───────────────────────── Runtime ─────────────────────────
FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 AS runtime

# The base image keeps its layout, paths and CA bundle; only the binary is
# replaced by the patched build above (root-owned, 0755).
COPY --from=caddy-build --chown=root:root --chmod=0755 /caddy /usr/bin/caddy

# No privileged port is used, so the binary must carry no file capability:
# the copied binary has none, and the build fails if getcap reports one.
# curl and the capability tools are not needed at run time. `apk upgrade`
# applies Alpine security fixes published after the pinned base digest
# (Phase 7.1D-1: zlib, busybox, OpenSSL). See
# docs/operations/release-artifacts.md.
RUN apk upgrade --no-cache \
 && test -z "$(getcap /usr/bin/caddy)" \
 && apk del --no-cache curl libcap libcap-utils libcap-setcap libcap-getcap \
 && addgroup -S -g 10002 web \
 && adduser -S -D -H -u 10002 -G web -s /sbin/nologin web \
 && mkdir -p /data /config /etc/caddy/access /etc/caddy/www \
 && chown 10002:10002 /data /config \
 && chmod 0700 /data /config

COPY --chown=root:root --chmod=0444 deploy/caddy/Caddyfile /etc/caddy/Caddyfile
COPY --chown=root:root --chmod=0444 deploy/caddy/access/open.caddy deploy/caddy/access/review.caddy /etc/caddy/access/
COPY --chown=root:root --chmod=0444 deploy/caddy/www/off.caddy deploy/caddy/www/on.caddy /etc/caddy/www/
COPY --from=build --chown=root:root /build/dist /srv

USER 10002:10002
EXPOSE 8080 8443
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
