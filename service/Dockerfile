# Nordlight support service image (Part J).
#
# Built from the repo root, not from service/: load_kb reads <repo>/kb (app/kb KB_DIR) and has to
# run inside the container. The root .dockerignore is an allowlist (service/ and kb/ only), so
# .env, eval/ and workflows/ never reach the build.
#
#   docker build -f service/Dockerfile -t nordlight-api .
#
# The image mirrors the repo layout, so the code's Path(__file__) lookups work unchanged:
#   /srv/service/  the service (working directory): app/, prompts/, migrations/, scripts/
#   /srv/kb/       the knowledge base
#   /srv/.env      absent on purpose: settings come from the environment (Compose, Container Apps)

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/service

# Dependencies in their own layer, so a code change doesn't reinstall them.
# `--group` needs pip 25.1+, newer than the base image's pip.
COPY service/pyproject.toml ./
RUN pip install --upgrade "pip>=25.1" && pip install --group runtime

COPY kb/ /srv/kb/
COPY service/ ./

# Non-root. The code stays owned by root, so the app can't rewrite its prompts or migrations.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin nordlight
USER nordlight

EXPOSE 8000

# /health answers 200 whenever the process is up (the body reports the database and model), so
# this checks the app, not its dependencies. Slim has no curl: use Python.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# --no-server-header: the public URL (Part L) needn't advertise "server: uvicorn".
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
