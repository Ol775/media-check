# Roadmap

Where Media check is and where it could go. Plans can change.

## To finish

- **First public release (v1.1.0).** Docker image and Homebrew formula are written and tested on a Mac; the image build and tap publish run on the first version tag.
- **Redeploying the VM.** It still runs 1.0.0. Before moving it to 1.1.0, save the four Open-in addresses on Settings (they no longer have built-in defaults); `scripts/deploy.sh` already ships the new files.

- **First full scan.** About 10,000 files haven't been read yet (it was stopped by hand). The weekly timer works through them, or press Start on the Scans page.
- **The 67-file Seerr backlog** is deliberately unannounced. Open issues for it only when ready (Seerr page).
- **Free space on D and F.** Not this project's job, but Health flags it and downloads fail without it.

## Ideas

- A direct Open in Jellyfin link to the item, not a search. Needs a Jellyfin API key on the VM.
- Decode-level checks (`ffmpeg` full decode) for a file the read-through passes but a player still stumbles on. About 20x slower, so on request only.
- A demo mode for the public: the dashboard already runs on invented data (`scripts/dev.py`).
- Email or push alerts when Health turns red, not only on the weekly report.

## Done

See [CHANGELOG.md](CHANGELOG.md).
