#!/bin/sh
# Build the image, run it on a two-file library and check the whole thing with scripts/smoke.py.   scripts/docker-smoke.sh [image]
set -eu
cd "$(dirname "$0")/.."
IMG="${1:-media-check:smoke}"
docker build -t "$IMG" .
T=$(mktemp -d); trap 'docker rm -f mc-smoke >/dev/null 2>&1 || true; docker run --rm -v "$T:/t" --entrypoint sh "$IMG" -c "rm -rf /t/config/* /t/config/.[!.]*" >/dev/null 2>&1 || true; rm -rf "$T"' EXIT
mkdir -p "$T/config" "$T/tv"
chmod 777 "$T/config" "$T/tv"                                              # the container runs as uid 1000, not as you
# build the library with the image's own ffmpeg, as the image's user
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/scripts:/s:ro" -v "$T/tv:/out" --entrypoint sh "$IMG" /s/smoke-library.sh /out    # files owned by you, so they can be cleaned up
docker run -d --name mc-smoke -p 18080:8080 -v "$T/config:/config" -v "$T/tv:/media/tv:ro" \
  -e MC_ROOTS=tv=/media/tv -e MC_PASSWORD=smoke-pw "$IMG" >/dev/null
for i in $(seq 1 30); do curl -fsS http://127.0.0.1:18080/healthz >/dev/null 2>&1 && break; sleep 1; done
python3 scripts/smoke.py http://127.0.0.1:18080 smoke-pw tv
# the container reports itself healthy and drives are read-only for it
for i in $(seq 1 12); do [ "$(docker inspect -f '{{.State.Health.Status}}' mc-smoke)" = healthy ] && break; sleep 5; done
[ "$(docker inspect -f '{{.State.Health.Status}}' mc-smoke)" = healthy ] || { echo "container never became healthy"; docker logs mc-smoke | tail -20; exit 1; }
if docker exec mc-smoke sh -c ': > /media/tv/should-fail' 2>/dev/null; then echo "the library is writable inside the container"; exit 1; fi
echo "docker smoke test passed"
