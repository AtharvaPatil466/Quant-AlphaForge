# Containerized Phase 2 forward paper trader — for VPS deployment (see DEPLOY.md).
#
# Build context is the REPO ROOT, not this sub-project: the canonical gauntlet
# package lives in the sibling ../alphaforge-gauntlet, so both trees must be
# inside the context. The image mirrors the repo layout under /srv.
#
#   docker compose -f deploy/docker-compose.yml build
#
# Fully pinned, same scheme as the microstructure collector: base image by tag +
# multi-arch index digest, every Python dep (transitives included) by == in
# deploy/requirements.lock, compiled from deploy/requirements.in (command in the
# lock header). Python 3.13 matches the laptop interpreter that produced the
# forward record. Bump the base with
#   docker buildx imagetools inspect python:3.13-slim-trixie
FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /srv/alphaforge-prediction

# --no-deps installs exactly the lock; pip check fails the build if it is incomplete.
COPY alphaforge-prediction/deploy/requirements.lock deploy/requirements.lock
RUN pip install --no-cache-dir --no-deps -r deploy/requirements.lock && pip check

# Gauntlet (afgauntlet) from source on PYTHONPATH: no setuptools build step, so
# nothing outside the lock is fetched. Its own deps (numpy, pandas) are in the lock.
COPY alphaforge-gauntlet/afgauntlet/ /srv/alphaforge-gauntlet/afgauntlet/
ENV PYTHONPATH=/srv/alphaforge-gauntlet

# Source only. data/ is a volume mount — never bake the journal into the image.
COPY alphaforge-prediction/ingest/     ingest/
COPY alphaforge-prediction/signals/    signals/
COPY alphaforge-prediction/validation/ validation/
COPY alphaforge-prediction/research/   research/
COPY alphaforge-prediction/scripts/    scripts/

# The wrapper defaults to the macOS framework interpreter; here it is plain python3.
ENV PAPER_TRADER_PYTHON=python3

# Batch job, not a daemon: invoked per-run via `docker compose run --rm`.
ENTRYPOINT ["scripts/run_paper_trader.sh"]
