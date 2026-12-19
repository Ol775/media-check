#!/usr/bin/env python3
"""Run the dashboard on your own machine with made-up data: python3 scripts/dev.py [port]

Nothing real is touched. The server's paths are pointed at a temp folder, systemd and the /mnt drives are faked,
and a demo library (invented titles, a few problems) is seeded the first time. Delete /tmp/media-check-dev to start over.
"""
import json, os, platform, random, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV = "/tmp/media-check-dev"      # outside the repo, so no local paths end up in screenshots
PORT = sys.argv[1] if len(sys.argv) > 1 else "8099"
os.makedirs(DEV, exist_ok=True)
os.environ.update(MC_STATE=DEV, MC_CONF=DEV, MC_DEV="1", PORT=PORT, MC_RUNNER="embedded", MC_SCANNER=os.path.join(ROOT, "src", "media-check.py"))
DB = os.path.join(DEV, "state.db")


def seed():
    import importlib.util
    sp = importlib.util.spec_from_file_location("mc", os.environ["MC_SCANNER"]); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
    rnd, now, c, n = random.Random(7), time.time(), mc.db(), 1000
    shows = ["Harbour Lights", "The Quiet Orchard", "Night Shift Radio", "Salt and Iron", "Paper Kingdoms", "Low Tide", "The Long Dry", "Glass Houses", "Northern Rail", "Small Hours"]
    films = ["Paper Moons", "The Last Ferry", "Copper Hill", "A Winter Garden", "Static", "Blue Hour", "The Lamplighter", "Second Sun", "Quarry Road", "Hollow Crown", "Tin Roof", "Night Market"]
    rows = []
    for i, s in enumerate(shows):
        d, n = "dfghkp"[i % 6], n + 1
        for se in (1, 2):
            for ep in range(1, rnd.randint(5, 9)):
                name = f"{s} ({2015 + i}) - S{se:02}E{ep:02} - Episode {ep} [WEBDL-1080p][AAC 2.0][h264]-DEMO.mkv"
                rows.append((f"/mnt/{d}/Plex/TV/{s} ({2015 + i}) {{tvdb-{n}}}/Season {se:02}/{name}", rnd.randint(14, 42) * 10**8, 2700 + rnd.randint(-300, 300)))
    for i, f in enumerate(films):
        d, n = "dfghkp"[(i * 5) % 6], n + 1
        rows.append((f"/mnt/{d}/Plex/Movies/{f} ({2000 + i * 2}) {{tmdb-{n}}}/{f} ({2000 + i * 2}) {{tmdb-{n}}} - [{'Bluray-2160p' if i % 4 == 0 else 'WEBDL-1080p'}][AAC 5.1][h265]-DEMO.mkv", rnd.randint(8, 60) * 10**9 // (10 if i % 4 else 1), 5400 + rnd.randint(-900, 1500)))
    bad = {3: ("ZERO", "empty file"), 11: ("TINY", "2.7 MB, far smaller than its siblings"), 25: ("ERROR", "Matroska: Element ends beyond its parent, the download was cut short"), 40: ("ERROR", "Invalid data found when processing input")}
    for i, (p, size, dur) in enumerate(rows):
        st, det = bad.get(i, ("OK", "") if i % 5 else ("PENDING", ""))
        c.execute("INSERT OR REPLACE INTO files(path,size,mtime,first_seen,checked,status,detail,duration,damage) VALUES(?,?,?,?,?,?,?,?,?)", (p, 0 if st == "ZERO" else size if st != "TINY" else 2 * 10**6, int(now - 10**6), now - 5 * 10**5, now - rnd.randint(300, 80000) if st != "PENDING" else None, st, det, dur if st == "OK" else None,
                  json.dumps(rnd.choice([{"n": 1, "first": 1900, "reach": 1900, "dur": 7300, "cut": True, "sev": "severe"}, {"n": 1, "first": 7180, "reach": 7180, "dur": 7300, "cut": True, "sev": "minor"}, {"n": 14, "first": 3700, "reach": 7300, "dur": 7300, "cut": False, "sev": "partial"}])) if st == "ERROR" else None))
    first = rows[0][0]
    for k, v in {"seerr_status": {"last_sync": now, "live": False, "ok": True, "error": "", "public_url": "https://seerr.example.com"}, "sonarr_slugs": {"1001": "harbour-lights"},
                 "last_scan": {"start": now - 7200, "end": now - 3600, "read": 180, "queued": 180, "bytes": 3 * 10**11, "deadline_hit": False, "kind": "weekly"}}.items():
        mc.setmeta(c, k, v)
    mc.setmeta(c, "scan_history", [mc.getmeta(c, "last_scan")])
    for m, lvl, src in (("Scan finished: 180 files read, 4 problem files in the library", "info", "scan"), ("File list refreshed (all drives): 2,014 files, 0 new", "info", "files"), ("Replacement requested: Quarry Road", "info", "replace")):
        mc.event(c, lvl, src, m)
    c.commit()


if not os.path.exists(DB):
    seed()


class R:
    def __init__(s, out): s.stdout, s.stderr, s.returncode = out, "", 0


SIZES = {d: (t * 10**12, int(f * 10**12)) for d, (t, f) in zip("dfghkp", ((11, .19), (2, .96), (3.6, 1.9), (5, 1.9), (5, 3.2), (12, 1.2)))}
class SV:
    def __init__(s, t, f): s.f_frsize, s.f_blocks, s.f_bavail, s.f_bfree = 4096, t // 4096, f // 4096, f // 4096
_isdir, _statvfs = os.path.isdir, os.statvfs
os.path.isdir = lambda p: len(p) == 6 and p.startswith("/mnt/") or _isdir(p)
os.statvfs = lambda p: SV(*SIZES[p[5]]) if len(p) == 6 and p.startswith("/mnt/") else _statvfs(p)
def run(cmd, **k):
    if "test" in cmd: return R(json.dumps({"ok": True, "detail": f"{cmd[-1].capitalize()} (demo)"}))
    return R("")
subprocess.run = run
platform.node = lambda: "media-check"

src = open(os.path.join(ROOT, "src", "web", "server.py")).read()
for old, new in ((' or not os.path.exists(p)', ''),
                 ('os.path.join(os.path.dirname(os.path.abspath(__file__)), "changelog.json")', repr(os.path.join(ROOT, "src", "web", "changelog.json"))),
                 ('"install": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))', '"install": "/opt/media-check"')):
    src = src.replace(old, new)
print(f"Media check demo on http://localhost:{PORT}  (Ctrl+C to stop)")
exec(compile(src, "server.py", "exec"), {"__name__": "__main__", "__file__": os.path.join(ROOT, "src", "web", "server.py")})
