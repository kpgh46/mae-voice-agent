# syntax=docker/dockerfile:1

# ── Base image ──────────────────────────────────────────────────────────────
# python:3.11-slim is the official, minimal Debian-based Python image.
# "slim" strips development tools and docs — keeps the image small without
# giving up OS-level packages we might need (unlike the musl-based alpine,
# which is incompatible with some C-extension wheels).
FROM python:3.11-slim

# ── Working directory ────────────────────────────────────────────────────────
# All subsequent COPY/RUN/CMD paths are relative to this directory inside
# the container. Creates /app if it doesn't exist.
WORKDIR /app

# ── Dependency layer (cached separately from app code) ───────────────────────
# Copy requirements.txt BEFORE the app source. Docker caches each layer by
# its content; if requirements.txt hasn't changed, Docker reuses the cached
# pip-install layer on rebuild even when app code has changed. This makes
# iterative rebuilds fast.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── Non-root user + writable directories ────────────────────────────────────
# Running as root inside a container is a security anti-pattern: a container
# escape or RCE vulnerability would give the attacker root on the host.
# We create an unprivileged system user (no home dir, no login shell) and
# switch to it before the app starts.
#
# mkdir + chown happen here (while still root) so appuser can write transcripts
# at runtime. chown must run before USER — after the switch we no longer have
# permission to change ownership.
RUN adduser --system --no-create-home appuser \
    && mkdir -p /app/transcripts \
    && chown appuser /app/transcripts
USER appuser

# ── Application source ───────────────────────────────────────────────────────
# Copy only the app/ package. Everything else (.env, tests/, tools/,
# transcripts/, .git/) is excluded by .dockerignore so it never enters the
# build context at all.
COPY app/ ./app/

# ── Exposed port ─────────────────────────────────────────────────────────────
# Documents that the container listens on 8000. EXPOSE does not publish the
# port to the host — that happens at `docker run -p 8000:8000` or in the
# Azure Container Apps ingress config.
EXPOSE 8000

# ── Entry point ──────────────────────────────────────────────────────────────
# Bind to 0.0.0.0 so uvicorn accepts connections from outside the container
# (127.0.0.1 would only accept loopback traffic, which is unreachable from
# the host or Azure's load balancer). --reload is intentionally omitted —
# it's a dev-only flag that watches the filesystem for changes, which adds
# overhead and instability in production.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
