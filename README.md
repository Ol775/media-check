<p align="center">
  <img src="docs/images/header.png" alt="Media check: finds empty, cut-short and damaged files in your library, replaces them through Sonarr and Radarr, and keeps Seerr in the loop." width="100%">
</p>

<h1 align="center">Media check: a health check for your media library</h1>

<div align="center">

![Python 3](https://img.shields.io/badge/Python-3-3ddbc0)
![Docker](https://img.shields.io/badge/install-Docker%20%C2%B7%20Portainer%20%C2%B7%20Homebrew-3ddbc0)
![ffmpeg](https://img.shields.io/badge/uses-ffmpeg-3ddbc0)
![Sign-in](https://img.shields.io/badge/sign--in-password%20%C2%B7%20proxy%20%C2%B7%20Cloudflare-3ddbc0)
![Drives read only](https://img.shields.io/badge/drives-read%20only-3ddbc0)

</div>

<p align="center"><a href="#features">Features</a> · <a href="#tour">Tour</a> · <a href="#install">Install</a> · <a href="#safety">Safety</a> · <a href="#faq">FAQ</a> · <a href="ROADMAP.md">Roadmap</a> · <a href="CHANGELOG.md">Changelog</a> · <a href="SECURITY.md">Security</a></p>

**Media check reads every video in a Plex or Jellyfin library, finds the empty, cut-short and damaged ones, emails you a weekly CSV, and can have Sonarr or Radarr delete and re-download a bad file and follow it to a verified copy.** It runs on a small VM with the drives mounted read-only, and has a dashboard for scans, problems, replacements, health and backups. It also talks to Seerr: a reported issue triggers a re-check and a plain-English reply, and problems the scan finds open issues.

> [!TIP]
> **Try the dashboard without a server:** `python3 scripts/dev.py` runs it on invented data at `http://localhost:8099`. Nothing real is touched.

## Features

- **Weekly scan** that reads new and changed files, plus a rotating slice so the whole library is covered every few weeks. A read-through (`ffmpeg -c copy`), not a full decode, so it's gentle on the network.
- **Targeted scans** of one drive, folder or file, run now or on a schedule, with a live progress bar and time left, and a Stop button.
- **Dashboard** with a library you can browse like Sonarr's, a Problems list, drives and storage, live CPU, memory and read speed, and four themes (Auto, Light, Dark, OLED).
- **Replace** a damaged file through Sonarr or Radarr with one click (or automatically, off by default and capped). It's followed through searching, downloading and import until a fresh scan reads the new file cleanly.
- **Seerr link** (two-way, dry-run until switched live): a reported issue gets its file re-read and a friendly reply; a verified replacement resolves the issue.
- **Health, Events, Backup and Updates** pages, as in Sonarr's System section: checks with a status dot, a history of everything that happened and who pressed what, daily database backups with restore, and the version and changes.
- **Tasks** page with every automatic job, its schedule and a Run now button, and a **Logs** page for the raw journal.
- **Open in** buttons for Jellyfin, Seerr, Sonarr and Radarr on every title.

> [!NOTE]
> Files are only ever deleted through Sonarr and Radarr. The drives are mounted read-only, so Media check itself cannot change them.

## Tour

### Your library at a glance

<p align="center"><img src="docs/images/tour-overview.png" alt="The Overview: totals, storage per drive, a progress ring and data read per hour" width="860"></p>

### Browse it like Sonarr

<p align="center"><img src="docs/images/tour-library.png" alt="The Library: a card per title with how much of it has been verified" width="860"></p>

### What needs attention

<p align="center"><img src="docs/images/tour-problems.png" alt="The Problems page: empty, too small and damaged files with the reason" width="860"></p>

### Scans, queued and live

<p align="center"><img src="docs/images/tour-scans.png" alt="The Scans page: pick a drive or folder, see the queue and what is being read" width="860"></p>

### Health, and where everything lives

<p align="center"><img src="docs/images/tour-health.png" alt="The Health page: checks, About and More info" width="860"></p>

### Storage

<p align="center"><img src="docs/images/tour-storage.png" alt="The Storage page: used, free and total per drive" width="860"></p>

The pictures use invented titles from the demo data.

## Install

Pick one. All three run the same dashboard and scanner; none needs Sonarr, Radarr or Seerr (they add replacing files and issue handling).

### Docker Compose or Portainer

```sh
curl -O https://raw.githubusercontent.com/Ol775/media-check/main/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/Ol775/media-check/main/.env.example
# edit .env (password, MC_ROOTS) and the two volume lines in docker-compose.yml, then:
docker compose up -d
```

Open `http://<this machine>:8080`. In Portainer: **Stacks > Add stack**, paste `docker-compose.yml`, set the variables under **Environment variables**, deploy. Update with `docker compose pull && docker compose up -d` (Portainer: **Pull and redeploy**). The image is `ghcr.io/ol775/media-check`, for amd64 and arm64. Mount your libraries read-only (`:ro`); Media check never writes to them.

### Homebrew (macOS, Linux)

```sh
brew install ol775/tap/media-check
$EDITOR "$(brew --prefix)/etc/media-check/media-check.env"      # set MC_ROOTS to your library folders
brew services start media-check
cat "$(brew --prefix)/var/media-check/initial-password"         # the generated sign-in password
```

Open `http://localhost:8080`, sign in as `admin`. Update with `brew upgrade media-check && brew services restart media-check`.

### A VM with systemd

The original install: a dedicated Ubuntu VM with systemd timers, an unprivileged web user and Cloudflare Access in front. Steps are in [docs/operations.md](docs/operations.md#the-systemd-install).

## Configuration

Settings come from environment variables, or from `media-check.env` in the config folder (`/config` in Docker). Variables win.

| Variable | What it does | Default |
|---|---|---|
| `MC_ROOTS` | Your libraries, `label=folder` separated by commas, e.g. `tv=/media/tv,movies=/media/movies`. A bare folder is labelled by its name. | the VM's `/mnt/d` ... `/mnt/p` |
| `MC_AUTH` | `password`, `proxy`, `cloudflare` or `none` (see below) | `cloudflare` if `ACCESS_TEAM` is set, else `password` |
| `MC_PASSWORD`, `MC_USER` | The password sign-in. With no password set, one is generated, saved to `initial-password` and printed once. | `admin` |
| `SONARR_URL` / `SONARR_KEY`, `RADARR_*`, `SEERR_*` | Optional connections. Test them on **Settings**. | off |
| `MC_PATH_MAP` | If Sonarr/Radarr see your folders under other names: `their-path=your-path`, comma separated, e.g. `/tv=/media/tv` | none |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TO` | Email the weekly CSV report | off |
| `MC_LINK_JELLYFIN`, `MC_LINK_SEERR`, `MC_LINK_SONARR`, `MC_LINK_RADARR` | Where the Open in buttons point (also editable on **Settings**) | none |
| `MC_BIND`, `PORT` | Listen address and port | `127.0.0.1` / `8080` (Docker: `0.0.0.0`) |
| `MC_UPDATE_CHECK` | `1` shows new GitHub releases on the Updates page (the only time it contacts GitHub) | `1` in Docker and Homebrew, else off |

Scan limits, schedules, replacement safeguards and skipped folders are on the **Settings** page.

### Sign-in

- **`password`** (default): a login page and a 12-hour session cookie. Five wrong passwords from one address lock it out for five minutes.
- **`proxy`**: your reverse proxy (Authelia, Authentik, oauth2-proxy, Tailscale) signs people in and passes the name in a header. Set `MC_TRUSTED_PROXIES` (addresses or networks the proxy connects from) and optionally `MC_PROXY_HEADER` (default `Remote-User`). A request from anywhere else is refused, and it won't start without `MC_TRUSTED_PROXIES`.
- **`cloudflare`**: behind Cloudflare Access; the server verifies the Access token itself. Needs `pip install "PyJWT[crypto]"` (already in the Docker image) and `ACCESS_TEAM` and `ACCESS_AUD`.
- **`none`**: no sign-in. Health shows a warning. Only for a machine nobody else can reach.

Whoever gets in has full control, and every action is recorded on **Events** with their name.

## Safety

- **Drives are read-only.** Media check never writes to them.
- **Automatic replacement is off** until you switch it on. It's capped per day, only touches files Sonarr or Radarr hold and monitor, waits for free space, ignores very new files, and pauses a drive that suddenly gains many problems (a sign of a drive fault, not bad files).
- **The Seerr link starts in dry-run.** It posts nothing until you press Go live, and the backlog of existing problems is never announced unless you ask.
- **API keys stay on the server** (root-only files on a VM, your env file or Docker secrets elsewhere). They can't be read or changed from the dashboard.
- **Sign-in is on by default.** With no `MC_PASSWORD` it generates one rather than running open.
- **Every action is recorded** on the Events page with the email of who did it.

See [SECURITY.md](SECURITY.md) for the full list.

## FAQ

**Does it decode the whole file?** No. It reads every byte through `ffmpeg -c copy`, which finds truncation and container damage. A file that reads cleanly but still stutters in a player could be a codec problem the read-through can't see. A decode check is on the [roadmap](ROADMAP.md).

**How long does a full pass take?** It depends on the drives and network. The first full scan of about 30 TB over gigabit takes several days, which is why the weekly run reads new files plus a slice and the rest in the background.

**Does it need Sonarr, Radarr or Seerr?** No. Without them it finds and reports problem files and emails the report; with them it can also replace files and answer Seerr issues.

**Why a separate machine and not the media server itself?** The media server's job is playback. A separate small VM can read the drives at low priority without getting in its way, and keeps the keys and the dashboard off it.

**Where is it documented?** [docs/architecture.md](docs/architecture.md) for how it fits together, [docs/operations.md](docs/operations.md) for deploying, backups and gotchas, and [AGENTS.md](AGENTS.md) for the rules anyone (or any AI agent) changing the code must keep.
