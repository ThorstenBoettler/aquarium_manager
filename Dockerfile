# Aquarien Manager als Docker-Image (zusätzlich zur Installation per deploy/install.sh).
# Stufe 1 baut das Frontend, Stufe 2 enthält nur Python, das Backend und das fertige Frontend.
# Die Pfade im Container entsprechen der normalen Installation:
#   /etc/aquarium/config.yaml   Konfiguration (Volume)
#   /var/lib/aquarium/          Datenbank, secret_key, backups/ (Volume)
#   /opt/aquarium/              Programm

# --------------------------------------------------------------- Frontend (plattformunabhängig, einmal bauen)
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npx ng build

# --------------------------------------------------------------- Laufzeit
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Berlin \
    AQUARIUM_CONFIG=/etc/aquarium/config.yaml \
    AQUARIUM_SUPERVISED=1

RUN groupadd --system --gid 1000 aquarium \
 && useradd --system --uid 1000 --gid aquarium --home-dir /var/lib/aquarium --shell /usr/sbin/nologin aquarium

WORKDIR /opt/aquarium/backend
COPY backend/requirements.txt backend/requirements.lock ./
RUN pip install -r requirements.lock

COPY --chown=root:root backend/ ./
RUN rm -rf tests pytest.ini requirements-dev.txt
COPY --from=frontend /src/frontend/dist/ /opt/aquarium/frontend/dist/
COPY config/config.example.yaml config/aquarium.env.example /opt/aquarium/config/
COPY docker/entrypoint.sh /usr/local/bin/aquarium-entrypoint
RUN chmod 755 /usr/local/bin/aquarium-entrypoint \
 && mkdir -p /etc/aquarium /var/lib/aquarium \
 && chown aquarium:aquarium /var/lib/aquarium

VOLUME ["/etc/aquarium", "/var/lib/aquarium"]
EXPOSE 8081

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8081/api/health', timeout=4).status == 200 else 1)"

ENTRYPOINT ["aquarium-entrypoint"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8081"]
