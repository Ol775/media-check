# Architecture

```
 media drives (SMB, read-only)         Sonarr / Radarr / Seerr (on Erid-1)
            |                                      ^
   +--------v---------+   writes    +--------------+-------------+
   |  media-check.py  |------------>|     state.db (SQLite)      |<-----+
   |  scan, refresh,  |             |  files, meta, replacements,|      |
   |  seerr, replace, |             |  schedules, events         |      |
   |  report, backup  |             +----------------------------+      |
   +--------^---------+                                                 |
            | systemd timers and sudo-started units            reads    |
   +--------+---------+   (writes meta and starts units          +------+-------+
   |   server.py      |    through fixed sudo rules)             |  browser     |
   |   dashboard API  |<-----------------------------------------+  (static JS) |
   +--------^---------+                                          +--------------+
            | Cloudflare tunnel + Access (checks the signed-in user's token)
```

## The scanner (`src/media-check.py`)

One script, one SQLite file. Every job is a subcommand run by a systemd timer or started from the dashboard:

| Command | What it does |
|---|---|
| `scan [--weekly]` | Read files with `ffmpeg -c copy` (a read-through with no decoding). The weekly run checks new and changed files plus a rotating slice, with a time limit. |
| `requests` | Targeted scans queued from the dashboard (a drive, a folder or one file). |
| `schedule-tick` | Starts due per-folder schedules. |
| `refresh` | Re-walks the drives for which files exist where, without reading any. Handles moves, changes and removals. |
| `seerr` | Two-way Seerr sync. Reported issues get their file re-read and a friendly reply. New problems open issues. Dry-run until switched live. |
| `replace` | Ask Sonarr/Radarr to delete a damaged file and search again, then follow it through downloading and import to a verified copy. |
| `report [--if-enabled]` | Weekly CSV, emailed through the mailer Worker. |
| `backup`, `housekeeping`, `apply`, `test` | Database backup, tidy-up, apply schedule settings to the timers, connection tests. |

Status values: `OK`, `PENDING` (not read yet), `ZERO` (empty), `TINY` (far smaller than expected), `ERROR` (ffmpeg found damage).

Rules the code keeps: the drives are mounted read-only and never written to; a drive that comes back empty never wipes its file list; every job records itself (`job:<id>` in `meta`) and failures become events.

## The dashboard (`src/web/`)

`server.py` is the Python standard library only: a threaded HTTP server that serves `static/` and a JSON API. It runs as the unprivileged user `mcweb` and:

- checks the Cloudflare Access token (`Cf-Access-Jwt-Assertion`) on every request. With `AUTH_MODE=portal`, anyone the sign-in portal admits to the app gets in.
- requires `X-Requested-With: media-check` on every POST (CSRF), and logs every action with the signed-in email.
- starts jobs only through exact `sudo systemctl start --no-block <unit>` rules (`deploy/sudoers/`).
- never holds the Sonarr, Radarr or Seerr keys. Those live in root-only files that only the scanner reads.

`static/` is plain HTML, CSS and JS with no build step: one `app.js` with hash routes. The CSP forbids inline styles, so widths are set through SVG attributes and classes.

## State

`/var/lib/media-check/` (root:mcweb, setgid): `state.db`, `backups/`, `reports/`, `requests/`, `progress/`, `replace/`. Everything the dashboard shows comes from there.
