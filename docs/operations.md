# Operations

Three ways to run it: [Docker/Portainer](../README.md#docker-compose-or-portainer), [Homebrew](../README.md#homebrew-macos-linux) and the systemd VM below. The first two run the scan jobs and timers inside the dashboard process (`MC_RUNNER=embedded`); the VM uses systemd (`MC_RUNNER=systemd`, picked automatically when `/run/systemd/system` exists).

## Docker and Homebrew

- **State** is `/config` (Docker volume) or `$(brew --prefix)/var/media-check`: the database, backups, reports, the session key and, if generated, `initial-password`. **Back that up.**
- **Logs:** `docker logs media-check` or `$(brew --prefix)/var/log/media-check.log`; the same lines are on the Logs page and in `media-check.log` in the state folder.
- **A job in the container** runs as a child process. `docker stop` ends them cleanly; a scan stopped that way is picked up again by the next one.
- **Run a scanner command by hand:** `docker exec media-check python /app/media-check.py report --no-send`.
- **Timers** follow the container's `TZ` (`TZ=Europe/London`).
- **Test a build:** `scripts/docker-smoke.sh` builds the image and checks it on a two-file library; `scripts/smoke.py` checks any running install.

## The systemd install

The original install. A VM with Python 3 and ffmpeg, your drives mounted read-only, the user `mcweb`, `/var/lib/media-check` (`root:mcweb`, `2775`), the units from `deploy/systemd/`, the sudoers from `deploy/sudoers/` (`visudo -cf` each), and root-only `web.env`, `arr.env`, `seerr.env`, `mailer.env` in `/opt/media-check/`.

## Deploy (systemd VM)

```sh
HOST=ubuntu@<vm> scripts/deploy.sh
```

Backs up every file it replaces on the VM (`*.bak-<timestamp>`), installs, restarts `media-web` and compares checksums. The scanner is read fresh by each job, so a scan or sync already running keeps the old code until it ends.

New timers or sudo rules aren't part of the script. Copy the file from `deploy/`, `visudo -cf` a sudoers file first, install it mode 440 `root:root`, then `systemctl daemon-reload && systemctl enable --now <timer>`.

## Roll back

The previous copies sit beside the live files: `/opt/media-check/media-check.py.bak-<stamp>`, `web/server.py.bak-<stamp>`, and `web.bak-<stamp>/` for the static files. Copy them back and `systemctl restart media-web`.

## Backups

The `media-backup` timer copies the database to `/var/lib/media-check/backups` daily at 03:30 and keeps 20. The Backup page does the same on demand, downloads one, and restores one (after taking a safety copy, and only when nothing is running). The API keys aren't in it.

## Run it locally

```sh
python3 scripts/dev.py          # demo data on http://localhost:8099, nothing real touched
scripts/test.sh                 # all checks
scripts/screenshots.sh          # refresh docs/images (needs Chrome)
```

## Things that have bitten before

- `systemctl restart` on a oneshot service blocks until it finishes. Use `start --no-block` from code.
- `systemctl show --timestamp` doesn't give timer times on systemd 255. `list-timers --output=json` does.
- A stalled SMB share must never hang a web request: storage reads run in a thread pool with a 5 s timeout.
- Hold the database lock only briefly. A scan commits after every file, or the Seerr sync fails with "database is locked".
- The CSP has no inline styles, so don't add `style="..."` in the JS.
- macOS `tar` adds extended attributes: set `COPYFILE_DISABLE=1`.
- A new column needs an `ALTER TABLE` in `db()`, because old databases won't get it from `SCHEMA`.
