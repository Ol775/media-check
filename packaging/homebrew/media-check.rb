class MediaCheck < Formula
  desc "Finds broken video files in a media library and replaces them via Sonarr/Radarr"
  homepage "https://github.com/Ol775/media-check"
  url "https://github.com/Ol775/media-check/archive/refs/tags/v1.1.0.tar.gz"
  sha256 "RELEASE_SHA256"
  head "https://github.com/Ol775/media-check.git", branch: "main"

  depends_on "ffmpeg"
  depends_on "python@3.13"

  def install
    libexec.install "src/media-check.py", "src/web"
    py = Formula["python@3.13"].opt_bin/"python3.13"
    (bin/"media-check").write <<~EOS
      #!/bin/bash
      exec "#{py}" "#{libexec}/media-check.py" "$@"
    EOS
    (bin/"media-check-web").write <<~EOS
      #!/bin/bash
      exec "#{py}" "#{libexec}/web/server.py" "$@"
    EOS
  end

  def post_install
    (var/"media-check").mkpath
    (etc/"media-check").mkpath
    conf = etc/"media-check/media-check.env"
    return if conf.exist?

    conf.write <<~EOS
      # Media check settings. After editing: brew services restart media-check

      # Your libraries: label=folder, comma separated. Media check only reads them.
      MC_ROOTS=media=/Volumes/Media

      # Sign-in: password (default; one is generated on first start, see `brew info media-check`), proxy, cloudflare or none.
      #MC_AUTH=password
      #MC_PASSWORD=choose-a-password

      # Optional: replace damaged files through Sonarr / Radarr, and handle Seerr issues.
      #SONARR_URL=http://localhost:8989
      #SONARR_KEY=
      #RADARR_URL=http://localhost:7878
      #RADARR_KEY=
      #SEERR_URL=http://localhost:5055
      #SEERR_KEY=
      # If Sonarr/Radarr call your folders something else: what-they-call-it=where-it-is-here
      #MC_PATH_MAP=/tv=/Volumes/Media/TV

      # Optional: the weekly report by email.
      #SMTP_HOST=smtp.example.com
      #SMTP_USER=
      #SMTP_PASSWORD=
      #SMTP_FROM=
      #SMTP_TO=
    EOS
  end

  service do
    run [opt_bin/"media-check-web"]
    keep_alive true
    working_dir var/"media-check"
    log_path var/"log/media-check.log"
    error_log_path var/"log/media-check.log"
    environment_variables MC_STATE:        var/"media-check",
                          MC_CONF:         etc/"media-check",
                          MC_BIND:         "127.0.0.1",
                          PORT:            "8080",
                          MC_RUNNER:       "embedded",
                          MC_INSTALL:      "brew",
                          MC_UPDATE_CHECK: "1",
                          PATH:            std_service_path_env
  end

  def caveats
    <<~EOS
      1. Tell it where your media is:  #{etc}/media-check/media-check.env  (MC_ROOTS)
      2. Start it:                     brew services start media-check
      3. Open http://localhost:8080 and sign in as "admin". The password is generated on first start:
           cat #{var}/media-check/initial-password
         (set MC_PASSWORD in the config file to choose your own)

      To reach it from other devices set MC_BIND=0.0.0.0 in the config file, and keep it behind a password or proxy.
      Cloudflare Access sign-in also needs:  #{Formula["python@3.13"].opt_bin}/pip3.13 install "PyJWT[crypto]"
    EOS
  end

  test do
    assert_match "usage", shell_output("#{bin}/media-check --help")
  end
end
