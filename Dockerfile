# The app image (research R7). Three stages: uv (the tool), builder (installs
# dependencies), runtime (only what the app needs to run, as a non-root user).
# Every base image is pinned by tag and digest; Dependabot updates them (R17).

# --- uv: a named stage so Dependabot can see and update the uv version ---------
FROM ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 AS uv

# --- builder: create /app/.venv from the lock file ------------------------------
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS builder
COPY --from=uv /uv /usr/local/bin/uv
# Compile .py to bytecode now (the runtime filesystem is read-only); copy files
# instead of hard-linking; use the image's Python, never download one.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, in their own layer: rebuilt only when the lock file
# changes, not on every code change.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-editable --no-install-project
# Then our own package. --no-editable copies it into .venv, so the runtime
# stage does not need src/.
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# --- runtime: just Python and the virtual environment ---------------------------
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS runtime
# Install Debian's security fixes. The official image is rebuilt only when its
# Debian base is, which lags security fixes by weeks; without this, image-scan
# fails on fixed HIGH CVEs we could not otherwise act on. The package lists are
# deleted afterwards, so they add nothing to the image.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
# Never run as root. 10001:10001 is an unprivileged user and group; no account is
# needed. (Without the group, the process would be in group 0, root's group.)
USER 10001:10001
EXPOSE 8000
# --factory: uvicorn calls create_app() to build the app.
CMD ["uvicorn", "text2sql.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
