import importlib.util, os, sqlite3, tempfile, time
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
mc.BACKUPS = tmp + "/backups"; mc.BACKUP_KEEP = 3
c = mc.db(); c.execute("INSERT INTO files(path,size,mtime,first_seen,checked,status,detail,duration) VALUES('/mnt/d/a.mkv',1,1,1,1,'OK','',60)"); mc.setmeta(c, "settings", {"tiny_mb": 7}); c.commit()
assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
# create: a real, checked copy that holds the data; temp files never listed
n1 = mc.backup_create("manual"); assert [b["name"] for b in mc.backup_list()] == [n1] and mc.backup_list()[0]["kind"] == "manual"
open(mc.BACKUPS + "/media-check-x.db.tmp", "w").write("junk"); open(mc.BACKUPS + "/notes.txt", "w").write("x"); assert len(mc.backup_list()) == 1
b = sqlite3.connect(mc.BACKUPS + "/" + n1); assert b.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1; b.close()
# restore brings back what was lost, keeps a safety copy of what was there, and the live DB stays in WAL mode
c.execute("DELETE FROM files"); mc.setmeta(c, "settings", {"tiny_mb": 99}); c.commit(); c.close()
time.sleep(1.1); safety = mc.backup_restore(n1)
c = mc.db(); assert c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1 and mc.getmeta(c, "settings") == {"tiny_mb": 7}
assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal" and safety.endswith("-pre-restore.db") and safety in [x["name"] for x in mc.backup_list()]
s = sqlite3.connect(mc.BACKUPS + "/" + safety); assert s.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0, "the safety copy is of the state before the restore"; s.close()
# refusals: path tricks, unknown names, damaged and foreign files
for bad in ("../s.db", "media-check-20260101-000000-auto.db", "x.db", "/etc/passwd", None):
    try: mc.backup_path(bad); raise SystemExit("accepted " + str(bad))
    except ValueError: pass
open(mc.BACKUPS + "/media-check-20200101-000000-auto.db", "wb").write(b"not a database at all" * 500)
try: mc.backup_restore("media-check-20200101-000000-auto.db"); raise SystemExit("restored garbage")
except (ValueError, sqlite3.DatabaseError): pass
f = sqlite3.connect(mc.BACKUPS + "/media-check-20200102-000000-auto.db"); f.execute("CREATE TABLE other(x)"); f.commit(); f.close()
try: mc.backup_restore("media-check-20200102-000000-auto.db"); raise SystemExit("restored a foreign db")
except ValueError as e: assert "isn't a Media check backup" in str(e)
assert c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1, "failed restores leave the live data alone"
# retention keeps the newest BACKUP_KEEP
for i in range(3): time.sleep(1.1); mc.backup_create("auto")
names = [x["name"] for x in mc.backup_list()]; assert len(names) == 3 and names == sorted(names, reverse=True), names
# the daily job records itself and an event; a failed job records an error event
with mc.job("backup") as j: mc.backup_job(j)
assert mc.getmeta(mc.db(), "job:backup")["ok"] and "media-check-" in mc.getmeta(mc.db(), "job:backup")["detail"]
try:
    with mc.job("boom"): raise OSError("nope")
except OSError: pass
ev = mc.db().execute("SELECT level,source,message FROM events ORDER BY id").fetchall()
assert ("info", "backup") == ev[0][:2] and ev[-1] == ("error", "task", "Task 'boom' failed: OSError: nope"), ev
# a scan records an event with its problem count
d = tmp + "/mnt/d"; os.makedirs(d + "/m"); mc.ROOTS = [d]
with open(d + "/m/A.mkv", "wb") as f: f.truncate(10 << 20)
mc.read_many = lambda c, todo, progress=None, **k: (len(todo), 3 << 20, 0)
mc.valid_root = lambda p: p
c = mc.db(); mc.targeted(c, d, False); c.close()
last = mc.db().execute("SELECT level,source,message FROM events ORDER BY id DESC LIMIT 1").fetchone(); assert last[1] == "scan" and "1 files read" in last[2], last
print("backup + event checks passed")
