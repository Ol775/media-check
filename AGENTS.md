# Instructions for AI coding agents

Media check scans a media library for damaged files, replaces them through Sonarr and Radarr, and talks to Seerr. It runs on one VM and deletes real files, so the bar for changes is high. Read [docs/architecture.md](docs/architecture.md) and [docs/operations.md](docs/operations.md) first; this file adds what an agent needs on top.

## Layout

| Path | What it is |
|---|---|
| `src/media-check.py` | The scanner and every scheduled job. All state in one SQLite file. |
| `src/web/server.py` | Dashboard API. Standard library only. |
| `src/web/static/` | Plain HTML, CSS, JS. No build step. |
| `src/web/changelog.json` | Feeds the Updates page and `CHANGELOG.md`. |
| `deploy/` | systemd units and sudoers rules as installed on the VM. |
| `tests/` | Plain-Python checks with mocks. `scripts/test.sh` runs them all. |
| `scripts/` | `test.sh`, `deploy.sh`, `dev.py` (demo server), `screenshots.sh`. |

## Build, test, run

```sh
scripts/test.sh            # must pass before a change is done
python3 scripts/dev.py     # the dashboard on invented data, http://localhost:8099
scripts/smoke.py URL PASSWORD tv   # end-to-end check of a running install
scripts/docker-smoke.sh    # build the image and smoke-test it (needs Docker)
HOST=user@vm scripts/deploy.sh   # to the VM (only when asked)
```

Anything that touches real drives, Sonarr, Radarr, Seerr or the VM can only be checked there. Say what you tested and what you could not.

## Rules that must not be broken

- **Never write to the media drives** and never add a way to. Deleting goes through Sonarr/Radarr.
- **Automatic replacement stays off** unless the user switched it on. Don't call the replace flow against real data without being asked.
- **Don't delete, replace or re-search a real file** unless the user asked for that file.
- **Seerr:** comments and issues only post while the link is live. Don't switch it live or post backlog issues unasked.
- **Keys stay root-only.** Never add a way to read or change the Sonarr, Radarr, Seerr or mailer keys from the dashboard, and never put one in the repo.
- **Fail closed.** A request with no valid Access token is a 401. A drive that looks empty never wipes the file list.
- **Deploy and send email only when asked.** Every deploy keeps backups on the VM.
- **The VM install must keep working unchanged.** `tests/test_systemd.py` pins the exact systemctl, sudo and journalctl commands; if it fails, you changed VM behaviour.
- **Publishing is the owner's call:** making the repo public, pushing a release tag (which builds and publishes the Docker image), or updating the Homebrew tap.
- **Library layout is configuration** (`MC_ROOTS`, `MC_PATH_MAP`). Never hard-code `/mnt/<letter>` or a folder name outside the defaults in `media-check.py`.
- **No personal details in the repo:** no real names, email addresses, tokens or home-folder paths in code, docs, tests or screenshots. Screenshots come from `scripts/dev.py` data only.

## Style

- British spelling in text. No emojis.
- Match the code around your change and `.editorconfig`.
- User-facing changes get a `src/web/changelog.json` entry (and bump `VERSION` in `src/media-check.py`), then regenerate `CHANGELOG.md`.
- Non-trivial logic gets a check in `tests/`. Check pages by screenshot, not by code alone.
- The CSP forbids inline styles: set widths through SVG attributes or classes.
