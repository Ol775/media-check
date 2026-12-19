"""Library folders you configure (MC_ROOTS), instead of the old /mnt/<letter> layout."""
import importlib.util, os, sys, tempfile, time
tmp = tempfile.mkdtemp()
tv, mv = os.path.join(tmp, "media", "tv"), os.path.join(tmp, "media", "Movies")
os.environ.update(MC_DB=tmp + "/s.db", MC_ROOTS=f"tv={tv}, {mv}", MC_PATH_MAP="/tv=" + tv + ",/movies=" + mv, MC_RUNNER="embedded")
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
assert mc.ROOTS == [tv, mv] and mc.label_of(tv) == "tv" and mc.label_of(mv) == "movies"
S = tv + "/Show (2020) {tvdb-5}/Season 01/Show - S01E02 - x.mkv"; M = mv + "/Film (2001) {tmdb-9}/Film.mkv"
assert mc.drive_of(S) == "tv" and mc.drive_of(M) == "movies" and mc.drive_of("/etc/passwd") == "other"
assert mc.rel(S) == "tv/Show (2020) {tvdb-5}/Season 01/Show - S01E02 - x.mkv" and mc.nice_root(tv) == "TV" and mc.nice_root("/elsewhere") == "/elsewhere"
for p in (tv, tv + "/Show (2020) {tvdb-5}"): os.makedirs(p, exist_ok=True)
os.makedirs(mv + "/Film (2001) {tmdb-9}", exist_ok=True)
assert mc.valid_root(tv) == tv and mc.valid_root(tv + "/Show (2020) {tvdb-5}")
for bad in (tmp, tv + "/../..", "/etc", mv + "x", "tv", tv + "/a\x00b"):
    try: mc.valid_root(bad); raise SystemExit("accepted " + repr(bad))
    except ValueError: pass
# Sonarr/Radarr's view of the paths becomes this machine's
assert mc.host_path("/tv/Show (2020) {tvdb-5}/x.mkv") == tv + "/Show (2020) {tvdb-5}/x.mkv" and mc.host_path("/movies/F/f.mkv") == mv + "/F/f.mkv" and mc.host_path("/other/x") == "/other/x"
# the database groups by label through drive()
c = mc.db(); now = time.time()
for p, st in ((S, "OK"), (M, "ERROR")): c.execute("INSERT INTO files(path,size,mtime,first_seen,checked,status,detail,duration) VALUES(?,?,?,?,?,?,?,?)", (p, 5_000_000, 1, now, now, st, "", None))
c.commit()
assert dict(c.execute("SELECT drive(path),COUNT(*) FROM files GROUP BY 1").fetchall()) == {"tv": 1, "movies": 1}
# a title folder is found wherever it sits under a root: root/<title>, root/Plex/<library>/<title>
os.makedirs(mv + "/Plex/Films/Other (2010) {tmdb-77}"); open(mv + "/Plex/Films/Other (2010) {tmdb-77}/o.mkv", "wb").write(b"x" * 2_000_000)
mc.refresh_for(c, {"mediaType": "movie", "tmdbId": 77})
assert c.execute("SELECT COUNT(*) FROM files WHERE instr(path,'{tmdb-77}')>0").fetchone()[0] == 1
# the report names the library, not a /mnt path
c.execute("UPDATE files SET checked=?", (now,)); c.commit()
assert mc.parse_roots("a=/x/a,/y/a,a=/z/a")[1] == {"/x/a": "a", "/y/a": "a2", "/z/a": "a3"}
for bad in ("relative/path", "/", ""):
    try: mc.parse_roots(bad); raise SystemExit("accepted " + repr(bad))
    except SystemExit as e: assert "MC_ROOTS" in str(e)
# the dashboard side
os.environ["MC_DEV"] = "1"; os.environ["MC_STATE"] = tmp
sp = importlib.util.spec_from_file_location("srv", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "web", "server.py")); srv = importlib.util.module_from_spec(sp); sp.loader.exec_module(srv)
assert srv.browse("")["dirs"] == ["tv", "movies"] and srv.browse("*")["path"] == "*" and "Show (2020) {tvdb-5}" in srv.browse(tv)["dirs"]
assert [d["drive"] for d in srv.storage()["drives"]] == ["tv", "movies"] and srv.roots()["roots"][1] == {"path": mv, "label": "movies"}
assert {d["drive"] for d in srv.overview()["drives"]} == {"tv", "movies"} and len(srv.problems({"drive": ["movies"]})["rows"]) == 1
print("library folder checks passed")
