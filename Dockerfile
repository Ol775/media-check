# Media check: scans a media library for empty, cut-short and damaged files. Alpine + Python + ffmpeg, no pip packages needed
# except PyJWT for the optional Cloudflare Access sign-in mode.
FROM python:3.13-alpine

RUN apk add --no-cache ffmpeg tini tzdata \
 && pip install --no-cache-dir "PyJWT[crypto]==2.*" \
 && addgroup -g 1000 mc && adduser -D -u 1000 -G mc mc \
 && mkdir -p /config /app && chown mc:mc /config

COPY src/ /app/
COPY docker/entrypoint.sh /entrypoint.sh

ENV MC_STATE=/config MC_CONF=/config MC_BIND=0.0.0.0 PORT=8080 MC_RUNNER=embedded MC_INSTALL=docker MC_UPDATE_CHECK=1 \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
LABEL org.opencontainers.image.title="Media check" \
      org.opencontainers.image.description="Finds empty, cut-short and damaged files in a media library; replaces them through Sonarr and Radarr." \
      org.opencontainers.image.source="https://github.com/Ol775/media-check"

USER mc
VOLUME /config
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8080'), timeout=4)"
ENTRYPOINT ["/sbin/tini", "--", "/entrypoint.sh"]
