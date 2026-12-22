FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libfribidi0 libharfbuzz0b fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# Build version (short commit SHA), passed in by the GitHub Actions workflow.
# Stamped into the ?v= of the css/js links so browsers always fetch fresh files after an update.
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION
RUN sed -i -E 's#(style\.css|[a-z-]+\.js)\?v=[^"]*#\1?v='"$APP_VERSION"'#g' app/static/index.html
ENV DATA_DIR=/data COVERS_DIR=/covers TV_DIR=/tv FONTS_DIR=/data/fonts ASSETS_DIR=/data/assets
# CardForge's Restart button only ends its own process when this says it runs in Docker (see app/restart.py): the container's
# restart policy (compose has restart: unless-stopped) then starts it again
ENV CARDFORGE_IN_DOCKER=1
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --retries=3 --start-period=10s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8765/api/health',timeout=4)" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8765"]
