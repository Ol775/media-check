#!/bin/sh
# Starts the dashboard (which runs the scan jobs itself). `docker run IMAGE scan`, `... report --no-send` etc. run the scanner command instead.
if [ "$#" -gt 0 ]; then exec python /app/media-check.py "$@"; fi
exec python /app/web/server.py
