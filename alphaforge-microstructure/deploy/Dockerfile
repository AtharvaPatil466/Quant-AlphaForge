# Containerized Phase 0 collector — for VPS deployment (see DEPLOY.md).
# Build from the alphaforge-microstructure/ directory:
#   docker compose -f deploy/docker-compose.yml up -d --build
#
# Fully pinned: base image by tag + multi-arch index digest, every Python dep
# (transitives included) by == in deploy/requirements.lock. Regenerate the lock
# with the command in its header; bump the base with
#   docker buildx imagetools inspect python:3.12-slim
FROM python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

WORKDIR /app

# --no-deps installs exactly the lock; pip check fails the build if it is incomplete.
COPY deploy/requirements.lock deploy/requirements.lock
RUN pip install --no-cache-dir --no-deps -r deploy/requirements.lock && pip check

COPY collector/ collector/
# validation/ so the region pre-check runs in-image: python -m validation.feed_probe
COPY validation/ validation/
COPY deploy/liveness.py deploy/liveness.py

# Same invocation as the launchd agent; data/ and logs/ are volume mounts.
CMD ["python", "-m", "collector.run_collector", "--symbol", "BTCUSDT", "--out", "data/"]
