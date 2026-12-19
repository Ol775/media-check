import csv, importlib.util, io, json, os, shutil, subprocess, sys, tempfile
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
mc.PROG = tmp + "/progress"

# --- the measure itself (no ffmpeg needed) ---
d = mc.damage_of([("File ended prematurely", 1800.0)], 1, 6000.0, 1800.0)
assert (d["sev"], d["cut"], d["n"], d["first"]) == ("severe", True, 1, 1800), d                      # cut off 30% in
assert mc.damage_of([("File ended prematurely", 5900.0)], 1, 6000.0, 5900.0)["sev"] == "minor"        # missing the last 100 s
assert mc.damage_of([("x", 4000.0)], 1, 6000.0, 6000.0)["sev"] == "partial"                           # first error 67% in
assert mc.damage_of([("x", 0.0), ("Last message repeated 40 times", 0.0)], 1, 6000.0, 6000.0)["n"] == 41   # repeats count as errors
assert mc.damage_of([("x", 5990.0)] * 60, 1, 6000.0, 6000.0)["sev"] == "partial"                      # clean to the end but riddled with errors
assert mc._at("Length 8 at pos 500 (0x1)", 0, 1000, 60) == 30                                         # byte offset beats the last progress tick
assert mc._at("Element at 0x64 ending at 0x90", 0, 200, 100) == 50
assert mc._at("nothing to find", 7, 1000, 60) == 7

# --- plain wording for Seerr ---
c = mc.db()
c.execute("INSERT INTO files(path,size,status,detail,duration,damage) VALUES('/mnt/d/Plex/Movies/Film (2020) {tmdb-7}/Film.mkv',1,'ERROR','File ended prematurely',7200,?)", (json.dumps(d | {"dur": 7200, "first": 1800}),))
c.execute("INSERT INTO files(path,size,status,detail,duration) VALUES('/mnt/d/Plex/Movies/Old (1999) {tmdb-8}/Old.mkv',1,'ERROR','x',7200)")
c.commit()
note = mc.playable_note(c, "/mnt/d/Plex/Movies/Film (2020) {tmdb-7}/Film.mkv")
assert "first 30 minutes of its 2 h 00 min should play before it stops" in note, note
assert mc.playable_note(c, "/mnt/d/Plex/Movies/Old (1999) {tmdb-8}/Old.mkv") == ""                            # never measured: no claim
bad = [("/mnt/d/Plex/Movies/Film (2020) {tmdb-7}/Film.mkv", "ERROR", "File ended prematurely", 1, 7200)]
assert note in mc.say_problem(bad, 1, note) and mc.say_problem(bad, 1).endswith(mc.NEXT_STEPS)
assert note.strip() in mc.say_opened(bad[0][0], "ERROR", "File ended prematurely", 1, note)

# --- the report CSV ---
rows = c.execute("SELECT status,path,size,duration,first_seen,checked,detail,damage FROM files WHERE status NOT IN('OK','PENDING')").fetchall()
assert len(rows[0]) == 8 and json.loads(rows[0][7])["first"] == 1800

# --- real videos (when ffmpeg is installed): clean, cut at 30%, cut at 99%, corrupted in the middle ---
if shutil.which("ffmpeg"):
    v = tmp + "/v"; os.makedirs(v)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25", "-f", "lavfi", "-i", "sine=frequency=440", "-t", "60",
                    "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "800k", "-c:a", "aac", "-y", v + "/good.mkv"], check=True)
    raw = open(v + "/good.mkv", "rb").read(); n = len(raw)
    open(v + "/cut30.mkv", "wb").write(raw[:n * 30 // 100]); open(v + "/cut99.mkv", "wb").write(raw[:n * 99 // 100])
    b = bytearray(raw)
    for off in range(int(n * .45), int(n * .45) + 6000, 3):
        b[off] = 0xFF
    open(v + "/mid.mkv", "wb").write(b)
    r = mc.read_check(v + "/good.mkv"); assert r[0] == "OK" and r[3] is None, r
    r = mc.read_check(v + "/cut30.mkv"); m = json.loads(r[3]); assert r[0] == "ERROR" and m["cut"] and m["sev"] == "severe" and 15 <= m["first"] <= 21, (r, m)
    r = mc.read_check(v + "/cut99.mkv"); m = json.loads(r[3]); assert m["cut"] and m["sev"] == "minor" and m["first"] >= 57, (r, m)
    r = mc.read_check(v + "/mid.mkv"); m = json.loads(r[3]); assert not m["cut"] and 24 <= m["first"] <= 30 and m["n"] >= 1, (r, m)   # damage starts 45% in
    # a stored result survives a re-queue being cleared
    c.execute("INSERT INTO files(path,size,status,detail,duration,damage) VALUES(?,1,'ERROR','x',60,?)", (v + "/mid.mkv", r[3])); c.commit()
    mc.read_many(c, [v + "/mid.mkv"])
    assert json.loads(c.execute("SELECT damage FROM files WHERE path=?", (v + "/mid.mkv",)).fetchone()[0])["first"] == m["first"]
else:
    print("ffmpeg not installed: skipped the real-video checks")
print("damage checks passed")
