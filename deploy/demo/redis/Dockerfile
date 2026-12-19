# Demo-only Redis 7.4 (deploy/demo/compose.demo.yml). The pinned upstream
# image (by tag AND index digest): Redis 7.4.12 on Alpine 3.22, a supported
# Alpine release, which fixes the Redis 7.4.7 CVEs (fixed upstream in 7.4.9)
# and no longer ships gosu (upstream uses setpriv). Plus the Alpine security
# updates published after that digest, as deploy/clamav and
# deploy/demo/postgres do. Entrypoint, user and paths are upstream's; the
# overlay runs it as UID 999 (the image's redis user), so the entrypoint's
# root-only setpriv branch never runs. The exact result is recorded by the
# built image's ID.
#
#   docker build --tag packly-demo-redis deploy/demo/redis
FROM redis:7.4.12-alpine3.22@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
RUN apk upgrade --no-cache
