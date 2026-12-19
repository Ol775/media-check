import importlib.util, json, os, tempfile, time, types
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
mc.ARR_ENV = tmp + "/arr.env"; mc.SEERR_ENV = tmp + "/seerr.env"; mc.REQ = tmp + "/req"
open(mc.ARR_ENV, "w").write("SONARR_URL=x\nSONARR_KEY=k\nRADARR_URL=x\nRADARR_KEY=k\n"); open(mc.SEERR_ENV, "w").write("SEERR_URL=x\nSEERR_KEY=k\n")
started = []; mc.subprocess.run = lambda cmd, **k: started.append(cmd) or types.SimpleNamespace(returncode=0, stdout="", stderr="")
calls, seerr = [], []
W = {"queue": {}, "has": False, "file": None}          # the pretend Sonarr
def fake(cfg, kind, method, path, body=None):
    if method != "GET": calls.append((method, path, body)); return {}
    if path.startswith("/queue"): return {"records": list(W["queue"].values())}
    if path == "/episode/7": return {"hasFile": W["has"], "episodeFileId": 55 if W["has"] else 0}
    if path == "/episodefile/55": return W["file"]
    raise AssertionError(path)
mc.aapi = fake; mc.sapi = lambda cfg, m, p, b=None: seerr.append((m, p, b)) or {}
c = mc.db(); cfg = mc.arr_cfg(); t0 = time.time()
OLD = "/mnt/d/Plex/TV/Show (2020) {tvdb-1}/Season 01/Show - S01E03 - old.mkv"; NEW = "/mnt/d/Plex/TV/Show (2020) {tvdb-1}/Season 01/Show - S01E03 - new.mkv"
c.execute("INSERT INTO replacements(at,path,title,kind,item_id,how,blocklisted,result,state,detail,updated,searched,retries) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0)",
          (t0, OLD, "Show S01E03", "SONARR", 7, "button", 0, "replaced", "searching", "Asked for a new copy", t0, t0))
mc.setmeta(c, "seerr_live", True); c.execute("INSERT INTO seerr_links VALUES(?,?,?,?)", (OLD, 42, t0, "reported")); c.commit()
def row(): return c.execute("SELECT state,detail,retries,new_path FROM replacements").fetchone()
def at(secs):                                           # pretend `secs` have passed since the search
    c.execute("UPDATE replacements SET at=?,searched=? WHERE id=1", (t0 - secs, t0 - secs)); c.commit()
# 1. just searched, nothing yet
mc.replace_track(c, cfg); assert row()[0] == "searching", row()
# 2. half an hour on, still nothing: no release
at(2000); mc.replace_track(c, cfg); assert row()[0] == "no release" and "searched again in a few hours" in row()[1], row()
# 3. six hours: the search is repeated, up to four times
at(7 * 3600); calls.clear(); mc.replace_track(c, cfg)
assert calls == [("POST", "/command", {"name": "EpisodeSearch", "episodeIds": [7]})] and row()[2] == 1 and "1 of 4" in row()[1], (calls, row())
# 4. Sonarr grabs something: progress shows
W["queue"][7] = {"episodeId": 7, "size": 4e9, "sizeleft": 1e9, "status": "downloading", "errorMessage": ""}
mc.replace_track(c, cfg); assert row()[0] == "downloading" and "75% of 4.0 GB" in row()[1], row()
# 5. imported: the scan is asked to read the new file, which Sonarr reports under its own container path
W["queue"].clear(); W["has"] = True; W["file"] = {"path": "/tv/d/Plex/TV/Show (2020) {tvdb-1}/Season 01/Show - S01E03 - new.mkv", "size": 4.2e9, "quality": {"quality": {"name": "WEBDL-1080p"}}}
mc.replace_track(c, cfg)
assert row()[0] == "imported" and row()[3] == NEW and "4.2 GB WEBDL-1080p" in row()[1], row()
req = json.load(open(os.path.join(mc.REQ, os.listdir(mc.REQ)[0]))); assert req["path"] == NEW and ["systemctl", "start", "--no-block", "media-requests.service"] in started
n = len(os.listdir(mc.REQ)); mc.replace_track(c, cfg); assert len(os.listdir(mc.REQ)) == n, "the scan is asked once, not every pass"
# 6. the scan reads it cleanly: verified, and the Seerr issue hears about it
c.execute("INSERT INTO files(path,size,mtime,first_seen,checked,status,detail,duration) VALUES(?,?,?,?,?,?,?,NULL)", (NEW, 4_200_000_000, 1, t0, t0, "OK", "")); c.commit(); seerr.clear()
mc.replace_track(c, cfg); assert row()[0] == "verified", row()
assert [x[1] for x in seerr] == ["/issue/42/comment", "/issue/42/resolved"] and "in good shape" in seerr[0][2]["message"] and "resolved" in seerr[0][2]["message"] and "/mnt/" not in seerr[0][2]["message"] and ".mkv" not in seerr[0][2]["message"], seerr
mc.replace_track(c, cfg); assert len(seerr) == 2, "finished rows are left alone"
# the two switches are independent, and nothing is posted unless the link is live
for comment, resolve, want in ((False, True, ["/issue/42/resolved"]), (True, False, ["/issue/42/comment"]), (False, False, [])):
    mc.setmeta(c, "seerr_comment", comment); mc.setmeta(c, "seerr_resolve", resolve); seerr.clear(); mc.seerr_note(c, OLD, "x", resolve=True)
    assert [x[1] for x in seerr] == want, (comment, resolve, seerr)
mc.setmeta(c, "seerr_live", False); seerr.clear(); mc.seerr_note(c, OLD, "x", resolve=True); assert not seerr, "dry run posts nothing"
mc.setmeta(c, "seerr_live", True); mc.setmeta(c, "seerr_comment", True); mc.setmeta(c, "seerr_resolve", True)
orig = mc.sapi
def flaky(cfg, m, p, b=None):
    if p.endswith("/comment"): raise OSError("boom")
    seerr.append((m, p, b))
mc.sapi = flaky; seerr.clear(); mc.seerr_note(c, OLD, "x", resolve=True); assert [x[1] for x in seerr] == ["/issue/42/resolved"], "a failed comment doesn't stop the resolve"; mc.sapi = orig
# 7. a replacement that is damaged too ends as 'bad' and says so
c.execute("UPDATE replacements SET state='imported'"); c.execute("UPDATE files SET status='ERROR'"); c.commit(); seerr.clear()
mc.replace_track(c, cfg); assert row()[0] == "bad" and "damaged too" in row()[1] and "had a problem too" in seerr[0][2]["message"] and len(seerr) == 1, (row(), seerr)   # a bad replacement is never resolved
# 8. nothing found for a week: give up
c.execute("UPDATE replacements SET state='no release',retries=4"); c.commit(); W["has"] = False; at(8 * 86400)
mc.replace_track(c, cfg); assert row()[0] == "gave up" and "indexers" in row()[1], row()
print("tracking checks passed")
