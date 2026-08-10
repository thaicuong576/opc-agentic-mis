FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY app/requirements.txt ./requirements.txt
RUN python -m pip wheel --wheel-dir /wheels -r requirements.txt

FROM python:3.12-slim AS runtime

ARG APP_UID=10001
ARG APP_GID=10001

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/app:/app/app/backend/core \
    HOME=/home/opc

RUN groupadd --gid "${APP_GID}" opc \
    && useradd --uid "${APP_UID}" --gid "${APP_GID}" --create-home --shell /usr/sbin/nologin opc

COPY --from=builder /wheels /wheels
RUN python -m pip install --no-cache-dir /wheels/* \
    && rm -rf /wheels

WORKDIR /app/app

COPY --chown=opc:opc app/backend ./backend
COPY --chown=opc:opc app/frontend ./frontend
COPY --chown=opc:opc app/scripts ./scripts
COPY --chown=opc:opc app/opc_mis ./opc_mis
COPY --chown=opc:opc app/sitecustomize.py ./
COPY --chown=opc:opc data/MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx \
    /app/data/MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx

RUN mkdir -p runtime/db runtime/documents runtime/exports \
    && chown -R opc:opc /app/app/runtime

USER opc

EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import json,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)); assert d['status']=='ok' and d['workbook_loaded'] and d['provider_ready'] and d['persistence_ready'] and d['access_control_enabled'] and d['auth_ready']"

CMD ["python", "-m", "uvicorn", "backend.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*"]

