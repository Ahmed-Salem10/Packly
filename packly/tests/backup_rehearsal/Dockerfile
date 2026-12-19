# Phase 7.1C-2: the backup and restore rehearsal environment (tests only).
#
# A throwaway PostgreSQL 16 server with pgvector (the server Packly runs on),
# its own pg_dump/pg_restore/psql 16, Redis, restic (the production backup
# image's own build, see below) and Python 3.13 via uv. The `backup`-marked tests run INSIDE it
# against 127.0.0.1, so the test guard's local-only rule holds and no host
# database is touched. Used by run.sh, locally and in CI.
FROM pgvector/pgvector:pg16@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates redis-server \
 && rm -rf /var/lib/apt/lists/*

# restic: exactly the binary the backup image ships. run.sh builds stage
# `restic-build` of packly/Dockerfile and passes it as the named build
# context "restic" (--build-context restic=docker-image://...), so the
# rehearsal exercises the production build, not a separate download.
COPY --from=restic --chmod=0755 /restic /usr/local/bin/restic
RUN restic version

COPY --from=ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy
RUN uv python install 3.13

COPY run-inside.sh /usr/local/bin/run-inside.sh
ENTRYPOINT ["bash", "/usr/local/bin/run-inside.sh"]
