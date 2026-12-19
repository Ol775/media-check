# Changelog

What changed in each version, newest first. The Updates page shows the same list (from `src/web/changelog.json`).

## 1.1.2: How damaged is it, plus fixes (2026-12-19)

- Damaged files now say how damaged: how far in they play clean, how many errors there were, and a Minor / Partial / Severe label (Problems page, file drawer, title page, report CSV and Seerr comments). Files already marked damaged show it once they're read again
- Re-reading a file clears its old damage measure; a file moved between drives keeps its result
- Overview: the Read speed tile shows the live rate for any running scan (folder and drive scans too), not just the full scan
- Phone layout: the bottom bar scrolls with room for every label and centres the open page, nothing hides behind it, the Storage table fits, and the header buttons are labelled

## 1.1.1: Maintenance (2026-12-19)

- Updated the build tooling (GitHub Actions) used to publish the Docker image and run tests; no change to how Media check behaves

## 1.1.0: Docker, Portainer and Homebrew (2026-12-18)

- Runs without systemd: the dashboard starts the scans and runs the timers itself (Docker, Portainer, Homebrew, macOS); a systemd VM works exactly as before
- Library folders are whatever you configure (`MC_ROOTS`), not just `/mnt/<letter>` drives; `MC_PATH_MAP` maps Sonarr/Radarr's folder names to yours
- Sign-in you can choose: password (login page), reverse proxy header, Cloudflare Access or none
- Settings and API keys can come from environment variables or one config file; the weekly report can be sent by SMTP
- Health treats Sonarr, Radarr and Seerr as optional and flags a library folder that isn't mounted
- Optional update check against GitHub releases, with the upgrade command for your install type

## 1.0.0: System pages (2026-12-18)

- Health, About, Updates, Events and Backup pages
- Daily database backup (03:30), restore and download
- Events page records scans, replacements, Seerr activity and every button press

## 0.9: Tasks and Storage (2026-12-18)

- Tasks page with Run now for every automatic job
- Storage page and Overview widget
- Refresh file list

## 0.8: Replacement and Seerr (2026-12-18)

- Replace via Sonarr/Radarr tracked to a verified copy
- Seerr issues resolved when the new file checks out
- Plain-English Seerr comments

## 0.7: First release (2026-12-17)

- Weekly CSV report, incremental and rolling scans
- Dashboard behind Cloudflare Access
- Targeted scans, schedules, Seerr link
