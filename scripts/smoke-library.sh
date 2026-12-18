#!/bin/sh
# Make the two-file library scripts/smoke.py checks: one real (tiny) video and one empty file. Needs ffmpeg.   scripts/smoke-library.sh DIR
set -eu
d="$1/Smoke Show (2020) {tvdb-1}/Season 01"
mkdir -p "$d"
# noisy video, so it is over the 1 MB "too small" line the scanner uses
ffmpeg -v error -y -f lavfi -i "testsrc=duration=6:size=640x360:rate=24,noise=alls=60:allf=t" -f lavfi -i sine=duration=6 -c:v libx264 -preset ultrafast -crf 18 -pix_fmt yuv420p -c:a aac -shortest "$d/Smoke Show - S01E01 - good.mkv"
: > "$d/Smoke Show - S01E02 - empty.mkv"
