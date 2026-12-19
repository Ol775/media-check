import importlib.util, json, os, sys, threading, time, tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
mc.SEERR_ENV = tmp + "/seerr.env"; calls = []
media = [{"id": 11, "mediaType": "movie", "tmdbId": 1271, "tvdbId": None}, {"id": 12, "mediaType": "tv", "tmdbId": 5, "tvdbId": 370853}, {"id": 13, "mediaType": "movie", "tmdbId": 99, "tvdbId": None}]
issues = []
def fake(cfg, method, path, body=None):
    if method == "GET":
        if path.startswith("/media"): return {"pageInfo": {"results": len(media)}, "results": media}
        if path.startswith("/issue"): return {"results": issues}
    calls.append(("/api/v1" + path, body)); return {"id": 500 + len(calls)}
mc.sapi = fake
open(mc.SEERR_ENV, "w").write("SEERR_URL=http://x\nSEERR_KEY=k\n")
mc.read_check = lambda p: ("OK", "", 3000.0)
c = mc.db(); now = time.time()
def add(p, st, d=""): c.execute("INSERT OR REPLACE INTO files(path,size,mtime,first_seen,checked,status,detail,duration) VALUES(?,?,?,?,?,?,?,NULL)", (p, 5_000_000, 1, now, now, st, d)); c.commit()
M = "/mnt/h/Plex/Movies/300 (2007) {tmdb-1271}/300.mkv"; T = "/mnt/d/Plex/TV/Masters (2024) {tvdb-370853}/Season 01/Masters - S01E02 - x.mkv"
add(M, "ERROR", "0x00 invalid"); add(T, "OK")
# 1. first run: baseline only, nothing posted even when live
mc.setmeta(c, "seerr_live", True); c.commit(); mc.seerr_sync(); assert calls == [], calls
assert c.execute("SELECT COUNT(*) FROM seerr_links WHERE note='baseline'").fetchone()[0] == 1
# 2. new problem (episode) -> one issue with season/episode
add(T, "ERROR", "Invalid data found"); mc.seerr_sync()
assert calls[-1][0] == "/api/v1/issue" and calls[-1][1]["mediaId"] == 12 and calls[-1][1]["problemSeason"] == 1 and calls[-1][1]["problemEpisode"] == 2, calls
n = len(calls); mc.seerr_sync(); assert len(calls) == n, "no duplicate issue"
# 3. transient timeout is not announced
add("/mnt/d/Plex/Movies/Slow (2000) {tmdb-99}/s.mkv", "ERROR", "read timed out"); mc.seerr_sync(); assert len(calls) == n
# 4. someone reports an issue on the movie -> re-read + comment
issues.append({"id": 77, "media": media[0], "problemSeason": 0, "problemEpisode": 0}); mc.seerr_sync()
assert calls[-1][0] == "/api/v1/issue/77/comment" and "in good shape" in calls[-1][1]["message"], calls[-1]
assert c.execute("SELECT status FROM files WHERE path=?", (M,)).fetchone()[0] == "OK"
# 5. dry run posts nothing but still re-reads
issues.append({"id": 78, "media": media[1], "problemSeason": 1, "problemEpisode": 2}); k = len(calls)
mc.setmeta(c, "seerr_live", False); c.commit(); mc.seerr_sync(); assert len(calls) == k and c.execute("SELECT result FROM seerr_seen WHERE issue_id=78").fetchone()[0].startswith("file OK")
issues[:] = [i for i in issues if i["id"] not in (77,)]   # the reported issue is resolved by now
# 6. backlog flag opens baseline rows (live)
add(M, "ERROR", "again"); c.execute("DELETE FROM seerr_links WHERE path=?", (M,)); c.execute("INSERT INTO seerr_links VALUES(?,0,?,'baseline')", (M, now)); c.commit()
mc.setmeta(c, "seerr_live", True); mc.setmeta(c, "seerr_backlog_open", True); c.commit(); mc.seerr_sync()
assert calls[-1][0] == "/api/v1/issue" and calls[-1][1]["mediaId"] == 11 and "problemSeason" not in calls[-1][1], calls[-1]
# targeted scan on a real temp tree (no ffmpeg needed: read_check stubbed)
mc.valid_root = lambda p: p
root = tmp + "/mnt/d/Show"; os.makedirs(root); open(root + "/a.mkv", "wb").write(b"x" * 2_000_000)
mc.ROOTS[:] = []; mc.targeted(c, root, False)
assert c.execute("SELECT status FROM files WHERE path=?", (root + "/a.mkv",)).fetchone()[0] == "OK"
mc.targeted(c, root, True); t = mc.getmeta(c, "targeted"); assert t["state"] == "done" and t["done"] == 1, t
assert t["total_bytes"] == 2_000_000 and t["done_bytes"] == 2_000_000, t
# schedule due logic: a schedule created now is not due until its next slot
c.execute("INSERT INTO schedules(path,force,days,at,enabled,created) VALUES(?,?,?,?,1,?)", (root, 1, "[0,1,2,3,4,5,6]", "00:00", now)); c.commit()
mc.os.makedirs(tmp + "/req", exist_ok=True); mc.REQ = tmp + "/req"; mc.subprocess.run = lambda *a, **k: None
mc.schedule_tick(); assert not os.listdir(mc.REQ), "new schedule must not fire retroactively"
c.execute("UPDATE schedules SET created=?", (now - 3 * 86400,)); c.commit(); mc.schedule_tick(); assert len(os.listdir(mc.REQ)) == 1
mc.schedule_tick(); assert len(os.listdir(mc.REQ)) == 1, "fires once per slot"
# preview lists what a dry run would open; toggles respected
issues[:] = [i for i in issues if i['id'] != 78]   # 78 was the same episode; it is resolved
mc.setmeta(c, "seerr_live", False); c.execute("DELETE FROM seerr_links WHERE path=?", (T,)); add(T, "ERROR", "bad"); c.commit(); mc.seerr_sync()
pv = mc.getmeta(c, "seerr_preview"); assert pv and pv[0]["name"].startswith("Masters") and pv[0]["episode"] == 2, pv
k = len(calls); mc.setmeta(c, "seerr_live", True); mc.setmeta(c, "seerr_auto_open", False); c.commit(); mc.seerr_sync(); assert len(calls) == k and mc.getmeta(c, "seerr_preview"), "auto-open off posts nothing"
mc.setmeta(c, "seerr_auto_open", True); c.commit(); mc.seerr_sync(); assert calls[-1][0] == "/api/v1/issue" and not mc.getmeta(c, "seerr_preview")
issues.append({"id": 90, "media": media[0], "problemSeason": 0, "problemEpisode": 0}); mc.setmeta(c, "seerr_comment", False); c.commit(); k = len(calls); mc.seerr_sync()
assert len(calls) == k and "300" in c.execute("select result from seerr_seen where issue_id=90").fetchone()[0], "comment off: nothing posted, title recorded"

# a long read must not hold the database write lock (it blocked the Seerr sync for minutes)
import sqlite3
root2 = tmp + "/mnt/d/Many"; os.makedirs(root2)
for n in range(6): open(f"{root2}/f{n}.mkv", "wb").write(b"x" * 1_500_000)
locks = []
def slow_read(p):
    time.sleep(0.3)
    try:
        w = sqlite3.connect(tmp + "/s.db", timeout=0.1); w.execute("INSERT OR REPLACE INTO meta VALUES('probe','1')"); w.commit(); w.close(); locks.append(False)
    except sqlite3.OperationalError:
        locks.append(True)
    return ("OK", "", 1.0)
mc.read_check = slow_read; mc.targeted(c, root2, False)
assert len(locks) == 6 and not any(locks), locks
print("no lock held during reads")
print("all checks passed")
