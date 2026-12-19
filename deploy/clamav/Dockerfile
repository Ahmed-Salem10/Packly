# Production image for the malware scanner (Phase 7.1D-1): the official
# ClamAV 1.4 image, pinned by tag AND index digest (verified from Docker Hub
# on 2026-12-18), with the Alpine security updates published after that
# digest applied on top, as the web and api images do. Without them the
# pinned image fails the release gate on busybox, ssl_client and libcurl
# (High, or unknown severity, with a fix available). Nothing else changes:
# the entrypoint, the user switching and the paths are the upstream image's.
#
#   docker build --tag packly-clamav deploy/clamav
#
# Runtime: see the clamav service in deploy/compose.prod.yml (documented
# exception to the hardening rules: the image starts as root to prepare its
# directories, then runs freshclam and clamd as its own unprivileged user).
FROM clamav/clamav:1.4@sha256:918b668d446b43590ab99ed418b987b38dd8785a938a8d6e15f6836961458a83

RUN apk upgrade --no-cache \
 && clamscan --version
