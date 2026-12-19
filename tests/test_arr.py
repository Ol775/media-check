import importlib.util, json, os, sys, tempfile, time, types
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
mc.ARR_ENV = tmp + "/arr.env"; mc.SEERR_ENV = tmp + "/seerr.env"; mc.ARR_DIR = tmp + "/replace"
open(mc.ARR_ENV, "w").write("SONARR_URL=x\nSONARR_KEY=k\nRADARR_URL=x\nRADARR_KEY=k\n"); open(mc.SEERR_ENV, "w").write("SEERR_URL=x\nSEERR_KEY=k\n")
calls, seerr = [], []
S = {"monitored": True}
TV = "/mnt/d/Plex/TV/Dexter Original Sin (2024) {tvdb-430780}/Season 01/Dexter Original Sin (2024) - S01E03 - x.mkv"
TV2 = "/mnt/d/Plex/TV/Dexter Original Sin (2024) {tvdb-430780}/Season 01/Dexter Original Sin (2024) - S01E04 - y.mkv"
MV = "/mnt/k/Plex/Movies/The Batman (2022) {tmdb-414906}/The Batman (2022) {tmdb-414906} - x.mkv"
def fake(cfg, kind, method, path, body=None):
    if method != "GET": calls.append((kind, method, path, body)); return {"id": 1}
    if path.startswith("/series?tvdbId=430780"): return [{"id": 928, "title": "Dexter: Original Sin", "monitored": S["monitored"]}]
    if path.startswith("/episodefile?seriesId=928"): return [{"id": 119388, "relativePath": "Season 01/Dexter Original Sin (2024) - S01E03 - x.mkv"}, {"id": 119389, "relativePath": "Season 01/Dexter Original Sin (2024) - S01E04 - y.mkv"}]
    if path.startswith("/episode?seriesId=928"): return [{"id": 7, "seasonNumber": 1, "episodeNumber": 3, "episodeFileId": 119388, "monitored": True}, {"id": 8, "seasonNumber": 1, "episodeNumber": 4, "episodeFileId": 119389, "monitored": True}]
    if path.startswith("/movie?tmdbId=414906"): return [{"id": 1191, "title": "The Batman", "monitored": True, "movieFile": {"id": 5, "relativePath": os.path.basename(MV)}}]
    if path.startswith("/config/mediamanagement"): return {"recycleBin": ""}
    if path.startswith("/history?") and "episodeId=7" not in path: return {"records": []}
    if path.startswith("/queue"): return {"records": []}
    if path.startswith("/episode/") or path.startswith("/movie/"): return {"hasFile": False}
    if path.startswith("/movie?tmdbId=") and int(path.split("=")[1]) < 8: n = int(path.split("=")[1]); return [{"id": 2000 + n, "title": f"M{n}", "monitored": True, "movieFile": {"id": 9000 + n, "relativePath": "m.mkv"}}]
    if path.startswith("/history?episodeId=7"): return {"records": [{"id": 77, "eventType": "downloadFolderImported"}, {"id": 76, "eventType": "grabbed"}]}
    return []
mc.aapi = fake
mc.sapi = lambda cfg, m, p, b=None: seerr.append((m, p, b)) or {}
mc.shutil.disk_usage = lambda p: types.SimpleNamespace(free=500e9)
c = mc.db(); now = time.time()
def add(p, st="ERROR", d="File ended prematurely", mt=1, ck=None): c.execute("INSERT OR REPLACE INTO files(path,size,mtime,first_seen,checked,status,detail,duration) VALUES(?,?,?,?,?,?,?,NULL)", (p, 2_000_000, mt, now, ck if ck is not None else now - 7200, st, d)); c.commit()
def rep(): return c.execute("SELECT how,blocklisted,result FROM replacements ORDER BY id").fetchall()
# 1. first replacement: delete + search, no blocklist
add(TV); assert mc.replace_file(c, mc.arr_cfg(), TV, "button") == "Dexter: Original Sin S01E03"
assert calls == [("SONARR", "DELETE", "/episodefile/119388", None), ("SONARR", "POST", "/command", {"name": "EpisodeSearch", "episodeIds": [7]})], calls
assert c.execute("SELECT COUNT(*) FROM files WHERE path=?", (TV,)).fetchone()[0] == 0 and rep() == [("button", 0, "replaced")], rep()
# 2. a healthy file is never touched
add(TV, "OK", ""); calls.clear()
try: mc.replace_file(c, mc.arr_cfg(), TV, "button"); assert False
except mc.Skip as e: assert "not a damaged" in str(e)
assert not calls
# 3. same item bad again: release is blocklisted before the delete
add(TV); calls.clear(); mc.replace_file(c, mc.arr_cfg(), TV, "button")
assert calls[0] == ("SONARR", "POST", "/history/failed/76", None) and calls[1][1] == "DELETE" and rep()[-1] == ("button", 1, "replaced"), (calls, rep())
# 4. third time: refused for auto, still possible by hand
add(TV); calls.clear()
try: mc.replace_file(c, mc.arr_cfg(), TV, "auto"); assert False
except mc.Skip as e: assert "twice" in str(e)
assert not calls
# 5. guards: low disk space, unmonitored
mc.shutil.disk_usage = lambda p: types.SimpleNamespace(free=1e9)
try: mc.replace_file(c, mc.arr_cfg(), TV, "button"); assert False
except mc.Skip as e: assert "GB free" in str(e)
mc.shutil.disk_usage = lambda p: types.SimpleNamespace(free=500e9); S["monitored"] = False
try: mc.replace_file(c, mc.arr_cfg(), TV, "button"); assert False
except mc.Skip as e: assert "monitored" in str(e)
S["monitored"] = True; assert not calls
# 6. movie via Radarr
add(MV, "TINY", "only 2000000 bytes"); mc.replace_file(c, mc.arr_cfg(), MV, "button")
assert calls == [("RADARR", "DELETE", "/moviefile/5", None), ("RADARR", "POST", "/command", {"name": "MoviesSearch", "movieIds": [1191]})], calls
# 7. Seerr note on a linked issue (live + comment on)
c.execute("DELETE FROM replacements"); add(TV); c.execute("INSERT OR REPLACE INTO seerr_links VALUES(?,?,?,?)", (TV, 42, now, "reported"))
mc.setmeta(c, "seerr_live", True); c.commit(); calls.clear(); mc.replace_file(c, mc.arr_cfg(), TV, "button")
assert seerr and seerr[-1][1] == "/issue/42/comment" and "fresh copy" in seerr[-1][2]["message"] and "requested" in seerr[-1][2]["message"], seerr
# 8. replace_run, auto OFF: preview only; Replace-button request is honoured
c.execute("DELETE FROM replacements"); add(TV); add(TV2); calls.clear(); mc.setmeta(c, "arr_auto", False); c.commit()
mc.replace_run(); assert not calls, calls
pv = mc.getmeta(c, "arr_preview"); assert [p["code"] for p in pv] == ["ready"] * 2 and pv[0]["steps"] == ["Delete the file from Sonarr", "Search Sonarr for a new copy"] and pv[0]["kind"] == "Sonarr", pv
os.makedirs(mc.ARR_DIR, exist_ok=True); json.dump({"path": TV2}, open(mc.ARR_DIR + "/1.json", "w")); mc.replace_run()
assert [x[2] for x in calls if x[1] == "DELETE"] == ["/episodefile/119389"] and not os.listdir(mc.ARR_DIR), calls
# 9. auto ON with a limit of 1: one replaced, the rest wait
add(TV2); calls.clear(); mc.setmeta(c, "settings", {"arr_cap": 1}); mc.setmeta(c, "arr_auto", True); c.commit(); mc.replace_run()
assert len([x for x in calls if x[1] == "DELETE"]) == 1, calls
add(TV); add(TV2); calls.clear(); mc.replace_run(); assert not calls and all(p["code"] == "cap" for p in mc.getmeta(c, "arr_preview")), mc.getmeta(c, "arr_preview")
# 10. drive brake: 8 fresh problems on F stops auto for that drive only; young files are left alone
mc.setmeta(c, "settings", {}); c.execute("DELETE FROM files"); c.execute("DELETE FROM replacements")
for n in range(8): add(f"/mnt/f/Plex/Movies/M{n} (2000) {{tmdb-{n}}}/m.mkv")
add(TV); add(TV2, mt=now - 100)       # TV2 was written 100 s ago: too new
calls.clear(); mc.replace_run()
acts = {os.path.basename(p["path"])[:12]: p["action"] for p in mc.getmeta(c, "arr_preview")}
pvs = mc.getmeta(c, "arr_preview"); assert [p["code"] for p in pvs if p["path"].startswith("/mnt/f/")] == ["brake"] * 8, [p["code"] for p in pvs]
assert [x[2] for x in calls if x[1] == "DELETE"] == ["/episodefile/119388"], calls
assert [p["code"] for p in mc.getmeta(c, "arr_preview") if p["path"] == TV2] == ["new"], "files from the last day are shown, held as too new"
# a blocklist step is announced in the preview when the item was replaced before
c.execute("DELETE FROM replacements"); c.execute("INSERT INTO replacements(at,path,title,kind,item_id,how,blocklisted,result,state) VALUES(?,?,?,?,?,?,?,?,?)", (now - 90000, TV, "x", "SONARR", 7, "button", 0, "replaced", "verified")); c.commit()
add(TV); pl = mc.plan(c, mc.arr_cfg(), TV); assert pl["release"] == {"id": 76, "title": ""} and pl["steps"][1].startswith("Blocklist"), pl
print("all replace checks passed")
