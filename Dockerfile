# syntax=docker/dockerfile:1
###############################################################################
# ASH — Autonomous Smart Helper
#
# Multi-stage image. Stage 1 installs the (pure-Python) runtime dependencies;
# stage 2 is a slim runtime image.
#
# Build for any platform:
#   docker buildx build --platform linux/amd64,linux/arm64 -t ash:latest .
#
# Run (loopback-only, as the server refuses non-loopback binds). Because the
# process listens on 127.0.0.1 inside the container, published ports cannot
# reach it (DNAT targets the container IP); on Linux use host networking:
#   docker run --rm --network host --env-file .env ash:latest
# On non-Linux hosts, run ASH natively (Mode A) instead.
###############################################################################

# ---------- Stage 1: install pure-Python dependencies ----------
FROM python:3-slim AS builder
WORKDIR /build
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --requirement requirements.txt

# ---------- Stage 2: slim runtime ----------
FROM python:3-slim AS runner
WORKDIR /ash
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=builder /usr/local /usr/local

# Non-root user for the UI (it binds loopback port 8765, no privileged ports).
# The user must exist before COPY --chown can resolve it.
RUN useradd --create-home --shell /bin/bash ash && \
    chown ash:ash /ash
# Application source (credentials are NOT copied; provide them via --env-file).
COPY --chown=ash:ash . /ash
USER ash

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import socket,sys; \
    s=socket.socket(); s.settimeout(2); \
    sys.exit(0 if s.connect_ex(('127.0.0.1',8765))==0 else 1)"

# Loopback-only by design: ash_ui.server.create_server refuses non-loopback
# hosts. The container is reachable on the host only via the published port.
CMD ["python", "ash.py", "ui", "--host", "127.0.0.1", "--port", "8765"]
