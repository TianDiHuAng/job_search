FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    BROWSER_PROFILE_ROOT=/app/browser-profiles \
    DISPLAY=:99

WORKDIR /app
COPY backend/requirements.txt /app/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/requirements.txt \
    && apt-get update \
    && apt-get install -y --no-install-recommends xvfb x11vnc libatomic1 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && python -m playwright install --with-deps chromium

COPY backend/ /app/
COPY browser/start.sh /usr/local/bin/jobpilot-browser-start
RUN chmod 0755 /usr/local/bin/jobpilot-browser-start \
    && mkdir -p /app/browser-profiles \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home app \
    && chown -R app:app /app /ms-playwright

USER app
EXPOSE 8765
ENTRYPOINT ["/usr/local/bin/jobpilot-browser-start"]
