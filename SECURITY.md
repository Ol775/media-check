# Security

A tool for a household's media server. These are the rules it keeps.

- **Sign-in is never off by accident.** The default is a password (generated and shown once if you don't set one). Alternatives: a trusted reverse-proxy header (accepted only from `MC_TRUSTED_PROXIES`, refused at startup without them), Cloudflare Access (the server verifies the token's signature, audience and expiry itself), or `none`, which Health flags.
- **Password sessions** are signed, `HttpOnly`, `SameSite=Strict` cookies lasting 12 hours; five wrong passwords from one address lock it out for five minutes; the session key is stored mode 600.
- **Everyone who gets in has full control**, and every action is logged to the Events page with their name.
- **API keys never reach the browser.** Sonarr, Radarr, Seerr and the mailer keys live in root-only files read by the scanner, not the web process, and can't be changed from the dashboard.
- **The web process is unprivileged.** On the systemd install (`mcweb`) it can only start named units through exact sudo rules and read one fixed `journalctl` command. In Docker it runs as a non-root user (uid 1000) with the libraries mounted read-only.
- **Don't expose the plain port to the internet.** Put it behind HTTPS (a reverse proxy or Cloudflare). The cookie is marked `Secure` when the proxy says the request was HTTPS.
- **Drives are read-only.** Files are deleted only through Sonarr and Radarr, and automatic replacement is off until switched on, capped per day and per drive.
- **POSTs need `X-Requested-With: media-check`** and a same-origin `Origin`.
- **Backups don't contain keys.**

Report a problem by messaging the owner directly. Please don't open a public issue.
