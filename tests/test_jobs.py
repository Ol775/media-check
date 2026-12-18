import importlib.util, os, subprocess, tempfile, time
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
d = tmp + "/mnt/d"; os.makedirs(d + "/Plex/Movies"); mc.ROOTS = [d]
with open(d + "/Plex/Movies/A (2020) {tmdb-1}.mkv", "wb") as f: f.truncate(3 << 20)
c = mc.db(); rec = lambda n: mc.getmeta(mc.db(), "job:" + n)
# a job records its run, and a failure with its reason (and still raises)
with mc.job("x") as j: j["detail"] = "did a thing"
r = rec("x"); assert r["ok"] and r["detail"] == "did a thing" and r["end"] >= r["start"], r
try:
    with mc.job("y"): raise OSError("disk gone")
except OSError: pass
r = rec("y"); assert not r["ok"] and r["detail"] == "OSError: disk gone", r
# refresh: skipped while a scan runs, otherwise a quiet re-walk that leaves the Scans page history alone
real = subprocess.run
subprocess.run = lambda cmd, **k: type("R", (), {"stdout": "active\n", "returncode": 0})()
with mc.job("refresh") as j: mc.refresh_all(j)
assert rec("refresh")["detail"] == "skipped: a scan is running" and c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
subprocess.run = lambda cmd, **k: type("R", (), {"stdout": "inactive\n", "returncode": 3})()
with mc.job("refresh") as j: mc.refresh_all(j)
assert rec("refresh")["detail"] == "1 files · 1 new", rec("refresh")
assert mc.getmeta(mc.db(), "targeted") is None and mc.getmeta(mc.db(), "targeted_history") is None, "nightly run must not touch the Scans page state"
with mc.job("refresh") as j: mc.refresh_all(j)
assert rec("refresh")["detail"] == "1 files · no changes"
subprocess.run = real
# housekeeping: stale progress files go, fresh ones stay, the database still works afterwards
mc.PROG = tmp + "/progress"; os.makedirs(mc.PROG)
old, new = mc.PROG + "/old.txt", mc.PROG + "/new.txt"
for p in (old, new): open(p, "w").write("x")
os.utime(old, (time.time() - 3 * 86400,) * 2)
with mc.job("housekeeping") as j: mc.housekeeping(j)
assert not os.path.exists(old) and os.path.exists(new) and "1 stale progress files removed" in rec("housekeeping")["detail"], rec("housekeeping")
assert mc.db().execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
print("job checks passed")
