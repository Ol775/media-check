import importlib.util, json, os, shutil, tempfile, time
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
d, k = tmp + "/mnt/d", tmp + "/mnt/k"; mc.ROOTS = [d, k]
for r in (d, k): os.makedirs(r + "/Plex/TV/Show (2020) {tvdb-1}/Season 01"); os.makedirs(r + "/Plex/Movies")
def vid(path, size=3 << 20, mtime=1_700_000_000):
    with open(path, "wb") as f: f.truncate(size)
    os.utime(path, (mtime, mtime))
E = lambda n: f"{d}/Plex/TV/Show (2020) {{tvdb-1}}/Season 01/Show - S01E0{n}.mkv"
for n in (1, 2, 3): vid(E(n), mtime=1_700_000_000 + n)
c = mc.db(); S = {}
mc.inventory(c, [d, k], stats=S); assert S == {"seen": 3, "added": 3, "changed": 0, "moved": 0, "removed": 0}, S
c.execute("UPDATE files SET status='OK',checked=5,duration=60 WHERE path IN(?,?)", (E(1), E(2))); c.commit()
mc.inventory(c, [d, k], stats=S); assert S["added"] == S["changed"] == S["moved"] == S["removed"] == 0 and S["seen"] == 3, "a refresh with nothing changed changes nothing"
# a new file, a deleted file, a replaced one
vid(f"{d}/Plex/Movies/Tenet (2020) {{tmdb-2}}.mkv"); os.unlink(E(3)); vid(E(2), size=4 << 20, mtime=1_700_000_002)
mc.inventory(c, [d, k], stats=S); assert (S["added"], S["removed"], S["changed"], S["moved"]) == (1, 1, 1, 0), S
st = lambda p: c.execute("SELECT status,checked,duration FROM files WHERE path=?", (p,)).fetchone()
assert st(E(2))[0] == "PENDING" and st(E(1)) == ("OK", 5, 60), "a changed file is read again; an untouched one keeps its result"
# a move between drives keeps its result (counted as moved, not as one added and one removed) when both are refreshed together
mv = f"{k}/Plex/TV/Show (2020) {{tvdb-1}}/Season 01/Show - S01E01.mkv"; os.makedirs(os.path.dirname(mv), exist_ok=True); shutil.move(E(1), mv); os.utime(mv, (1_700_000_001, 1_700_000_001))
mc.inventory(c, [d, k], stats=S); assert (S["moved"], S["added"], S["removed"]) == (1, 0, 0), S
assert st(mv) == ("OK", 5, 60) and st(E(1)) is None, (st(mv), st(E(1)))
# a copy to a second place is a new file, not a move (the original is still there)
vid(f"{k}/Plex/Movies/copy.mkv", mtime=1_700_000_001); mc.inventory(c, [d, k], stats=S); assert S["added"] == 1 and S["moved"] == 0, S
# a folder emptied on purpose (its drive still lists files) is really empty: its rows go; a drive that comes back empty is protected
vid(E(3)); mc.inventory(c, [d, k], stats=S); assert st(E(3)) and True
os.unlink(E(3)); os.unlink(E(2)); fold = os.path.dirname(E(3)); vid(f"{d}/Plex/other.mkv")
bad = mc.inventory(c, [fold], partial=True, stats=S); assert bad == [] and st(E(3)) is None and st(E(2)) is None and S["removed"] >= 2, (bad, S)
# an unreachable drive is reported and its files are NOT treated as deleted
mc.inventory(c, [d, k]); shutil.rmtree(k); os.makedirs(k); before = c.execute("SELECT COUNT(*) FROM files").fetchone()[0]
bad = mc.inventory(c, [d, k], stats=S); assert bad == [k] and c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == before and S["removed"] == 0, (bad, S)
# the refresh command: state, history and log line, and it reads nothing
calls = []; mc.read_many = lambda *a, **kw: calls.append(a) or (0, 0, 0)
mc.refresh_list(c, [d]); t = mc.getmeta(c, "targeted")
assert t["state"] == "done" and t["refresh"] and t["path"] == d and t["seen"] >= 1 and "removed" in t and not calls, t
assert mc.getmeta(c, "targeted_history")[-1]["refresh"] is True
mc.refresh_list(c, [d, k]); assert mc.getmeta(c, "targeted")["path"] == "all drives" and mc.getmeta(c, "targeted")["unreachable"] == [k], mc.getmeta(c, "targeted")
# through the request queue
mc.REQ = tmp + "/req"; os.makedirs(mc.REQ, exist_ok=True)
with open(mc.REQ + "/1-web.json", "w") as f: json.dump({"path": d, "roots": [d], "refresh": True}, f)
mc.valid_root = lambda p: p; mc.requests(); assert mc.getmeta(c, "targeted")["refresh"] and not os.listdir(mc.REQ) and not calls
print("refresh checks passed")
