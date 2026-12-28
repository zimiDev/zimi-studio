# Base image is pinned by tag only: a digest could not be resolved offline.
# Before relying on reproducibility run `docker pull python:3.12-slim` and pin the digest here.
FROM python:3.12-slim

# 0 = no transcription. 1 = pip install faster-whisper at build time (needs network).
# The model itself is not baked in; see docs/DEPLOY.md.
ARG WITH_WHISPER=0

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fontconfig \
      fonts-dejavu-core fonts-liberation2 fonts-liberation-sans-narrow fonts-lato fonts-noto-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-optional.txt ./
RUN if [ "$WITH_WHISPER" = "1" ]; then pip install --no-cache-dir -r requirements-optional.txt; fi

# Only application code. No .claude/, no operator media, no user library content.
COPY studio studio
COPY web web

RUN useradd -m -u 1000 studio \
 && mkdir -p input output projects library/brands library/templates library/trends \
 && chown -R studio:studio input output projects library

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ZIMI_CONTAINER=1 \
    HOME=/tmp XDG_CACHE_HOME=/tmp/.cache HF_HOME=/app/library/.models
USER 1000:1000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/api/health',timeout=4)"]

ENTRYPOINT ["python", "-m", "studio.cli"]
CMD ["serve", "--port", "8765"]
