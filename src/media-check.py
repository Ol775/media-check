#!/usr/bin/env python3
"""Weekly media integrity check.  `media-check.py scan [--deadline-hours N]` | `report [--no-send]`.

scan:   inventory the read-only SMB mounts, flag 0-byte / tiny files for free, then fully read
        (ffprobe + `ffmpeg -c copy` to null) every new/changed file and a rolling slice of the rest.
report: CSV of every problem + summary, emailed through the media-check-mailer Worker.
"""
import argparse, contextlib, csv, fcntl, glob, hashlib, io, itertools, json, os, re, shutil, sqlite3, subprocess, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

VERSION = "1.1.2"
CONF = os.environ.get("MC_CONF", "/opt/media-check")             # where the .env files live (a VM: /opt/media-check; Docker: /config)
DB = os.environ.get("MC_DB") or os.path.join(os.environ.get("MC_STATE", "/var/lib/media-check"), "state.db")
STATE = os.path.dirname(DB)


def load_conf_env():
    """CONF/media-check.env is the one file a Docker or Homebrew install configures; its values become environment variables unless already set."""
    try:
        for l in open(os.path.join(CONF, "media-check.env")):
            k, eq, v = l.strip().partition("=")
            if eq and k and not k.startswith("#"):
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))
    except OSError:
        pass


load_conf_env()
# systemd on a VM runs the jobs; anywhere else (Docker, Homebrew) the dashboard process runs them itself. MC_RUNNER=systemd|embedded overrides the guess.
SYSTEMD = {"systemd": True, "embedded": False}.get(os.environ.get("MC_RUNNER", ""), os.path.isdir("/run/systemd/system"))
ENV = os.path.join(CONF, "mailer.env")
SEERR_ENV = os.path.join(CONF, "seerr.env")
REQ = os.path.join(STATE, "requests")
REPORTS = os.path.join(STATE, "reports")
DEFAULT_ROOTS = ",".join(f"{d}=/mnt/{d}" for d in "dfghkp")        # the original layout: six drives mounted at /mnt/<letter>


def parse_roots(spec):
    """'tv=/media/tv,/media/movies' -> ([paths], {path: label}). The label is what the dashboard and reports call the folder; it defaults to the folder's name."""
    roots, labels = [], {}
    for part in (x.strip() for x in spec.split(",")):
        if not part:
            continue
        label, eq, path = part.partition("=")
        if not eq or part.startswith("/"):
            label, path = "", part
        path = os.path.normpath(path.strip())
        if not os.path.isabs(path) or path == "/":
            raise SystemExit(f"MC_ROOTS: '{part}' is not an absolute folder (use /media/tv or tv=/media/tv)")
        label = re.sub(r"[^a-z0-9_-]+", "-", (label.strip() or os.path.basename(path)).lower()).strip("-") or "library"
        if path in labels:
            continue
        base, n = label, 2
        while label in labels.values():
            label, n = f"{base}{n}", n + 1
        roots.append(path)
        labels[path] = label
    if not roots:
        raise SystemExit("MC_ROOTS names no folders")
    return roots, labels


ROOTS, LABELS = parse_roots(os.environ.get("MC_ROOTS") or DEFAULT_ROOTS)


def root_of(p):
    """The library folder a path is inside (the longest match), or None."""
    best = None
    for r in ROOTS:
        if (p == r or p.startswith(r + "/")) and (best is None or len(r) > len(best)):
            best = r
    return best


def label_of(root):
    return LABELS.get(root) or os.path.basename(root).lower()


def drive_of(p):
    """'d' for /mnt/d/..., 'tv' for /media/tv/...: what the dashboard groups by."""
    r = root_of(p)
    return label_of(r) if r else "other"


def nice_root(r):
    return label_of(r).upper() if r in ROOTS else r


def rel(p):
    """The path as shown in reports: label + the path inside it (d/Plex/TV/Show/...)."""
    r = root_of(p)
    return label_of(r) + p[len(r):] if r else p.lstrip("/")


def read_env(path, keys=()):
    """A .env file (if there is one) overlaid with the same keys from the environment. Raises FileNotFoundError when neither names anything."""
    out = {}
    try:
        out = dict(l.strip().split("=", 1) for l in open(path) if "=" in l and not l.lstrip().startswith("#"))
    except OSError:
        pass
    out.update({k: os.environ[k] for k in keys if os.environ.get(k)})
    if not out:
        raise FileNotFoundError(path)
    return out


def kick(unit):
    """Ask for a job to start now. systemd starts it; the embedded runner notices the request folder by itself, so there is nothing to do."""
    if SYSTEMD:
        subprocess.run(["systemctl", "start", "--no-block", unit + ".service"])
VIDEO = (".mkv", ".mp4", ".avi", ".m4v", ".ts", ".mov", ".wmv")
SKIP = {"$RECYCLE.BIN", "System Volume Information", "Recovery", "Transcode Cache"}
# Everything the dashboard's Settings page can change. Numbers are (default, min, max); load_conf() copies the saved values
# over the module globals below each time a command starts, and the dashboard server validates with clean_settings().
NUM = {"workers": (2, 1, 4), "tiny_mb": (1, 1, 500), "retry_secs": (30, 0, 600), "slice_weeks": (6, 1, 26), "deadline_h": (33, 1, 120),
       "arr_cap": (10, 1, 100), "arr_min_free_gb": (20, 1, 2000), "arr_min_age_h": (24, 0, 720), "arr_brake": (8, 1, 200)}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULTS = {**{k: v[0] for k, v in NUM.items()}, "scan_day": "tue", "scan_time": "00:00", "report_day": "wed", "report_time": "12:00",
            "report_enabled": True, "exclude": [], "jellyfin_url": os.environ.get("MC_LINK_JELLYFIN", ""), "seerr_url": os.environ.get("MC_LINK_SEERR", ""),
            "sonarr_url": os.environ.get("MC_LINK_SONARR", ""), "radarr_url": os.environ.get("MC_LINK_RADARR", "")}      # the addresses the Open in ... buttons use
TINY = 1 << 20          # video under tiny_mb MiB is flagged
SLICE = 1 / 6           # rolling re-read: every file re-read about every slice_weeks weeks
WORKERS = 2             # reads at once (gigabit is the limit); raise only if the network allows
RETRY = 30              # seconds before the one retry of a failed read
EXCLUDE = ()            # path fragments the scan ignores
FILE_TIMEOUT = 4 * 3600
BENIGN = "non monotonically increasing dts"   # null-muxer timestamp quirk of -c copy, not damage

SCHEMA = """CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, size INT, mtime INT, first_seen REAL,
  checked REAL, status TEXT, detail TEXT, duration REAL);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS schedules(id INTEGER PRIMARY KEY, path TEXT, force INT, days TEXT, at TEXT, enabled INT, created REAL, last_run REAL);
CREATE TABLE IF NOT EXISTS seerr_links(path TEXT PRIMARY KEY, issue_id INT, created REAL, note TEXT);
CREATE TABLE IF NOT EXISTS seerr_seen(issue_id INT PRIMARY KEY, handled REAL, result TEXT);
CREATE TABLE IF NOT EXISTS replacements(id INTEGER PRIMARY KEY, at REAL, path TEXT, title TEXT, kind TEXT, item_id INT, how TEXT, blocklisted INT, result TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts REAL, level TEXT, source TEXT, message TEXT, who TEXT);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);"""


def db():
    c = sqlite3.connect(DB, timeout=60)
    c.execute("PRAGMA journal_mode=WAL")
    c.create_function("drive", 1, drive_of, deterministic=True)
    c.executescript(SCHEMA)
    for col in ("state TEXT", "detail TEXT", "updated REAL", "new_path TEXT", "retries INT DEFAULT 0", "searched REAL"):   # replacements grew these later
        try:
            c.execute("ALTER TABLE replacements ADD COLUMN " + col)
        except sqlite3.OperationalError:
            pass
    try:
        c.execute("ALTER TABLE files ADD COLUMN damage TEXT")     # how bad a damaged file is: JSON from damage_of()
    except sqlite3.OperationalError:
        pass
    load_conf(c)
    return c


def clean_settings(raw):
    """Validate a settings dict from the dashboard: returns the cleaned values, or raises ValueError with a message to show."""
    if not isinstance(raw, dict):
        raise ValueError("settings must be an object")
    out = {}
    for k, v in raw.items():
        if k in NUM:
            _, lo, hi = NUM[k]
            try:
                n = int(v)
            except (TypeError, ValueError):
                raise ValueError(f"{k}: needs a whole number")
            if not lo <= n <= hi:
                raise ValueError(f"{k}: must be between {lo} and {hi}")
            out[k] = n
        elif k in ("scan_day", "report_day"):
            if v not in DAYS:
                raise ValueError(f"{k}: pick a day")
            out[k] = v
        elif k in ("scan_time", "report_time"):
            if not isinstance(v, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
                raise ValueError(f"{k}: needs a time like 12:00")
            out[k] = v
        elif k == "report_enabled":
            out[k] = bool(v)
        elif k in ("jellyfin_url", "seerr_url", "sonarr_url", "radarr_url"):      # where the "Open in ..." buttons point; blank hides them
            v = str(v).strip().rstrip("/")
            if v and (len(v) > 200 or not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?(/[^\s?#@]*)?", v)):
                raise ValueError(f"{k}: needs an address like https://jellyfin.example.com")
            out[k] = v
        elif k == "exclude":
            if not isinstance(v, list) or len(v) > 50:
                raise ValueError("exclude: at most 50 entries")
            items = []
            for x in v:
                x = str(x).strip()
                if not x:
                    continue
                if len(x) > 120 or re.search(r"[\x00-\x1f]", x):
                    raise ValueError("exclude: entries are text up to 120 characters")
                if x not in items:
                    items.append(x)
            out[k] = items
        else:
            raise ValueError(f"unknown setting {k}")
    return out


def conf(c, k):
    return getmeta(c, "settings", {}).get(k, DEFAULTS[k])


def load_conf(c):
    global TINY, SLICE, WORKERS, RETRY, EXCLUDE, ARR_CAP, ARR_MIN_FREE, ARR_MIN_AGE, ARR_BRAKE
    TINY, SLICE, WORKERS, RETRY = conf(c, "tiny_mb") << 20, 1 / conf(c, "slice_weeks"), conf(c, "workers"), conf(c, "retry_secs")
    EXCLUDE = tuple(x.lower() for x in conf(c, "exclude"))
    ARR_CAP, ARR_MIN_FREE, ARR_MIN_AGE, ARR_BRAKE = conf(c, "arr_cap"), conf(c, "arr_min_free_gb") * 1e9, conf(c, "arr_min_age_h") * 3600, conf(c, "arr_brake")


def setmeta(c, k, v):
    c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, json.dumps(v)))


def getmeta(c, k, default=None):
    r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else default


def inventory(c, roots, partial=False, stats=None):
    """Walk roots; new/changed -> PENDING, 0-byte -> ZERO, tiny -> TINY (both final, no read); vanished -> deleted.
    A file that vanished from one place and appeared elsewhere with the same name, size and date is a move: it keeps its result instead of being read again.
    `stats`, if given, is filled in: seen, added, changed, moved, removed."""
    now, seen, bad_roots = time.time(), set(), []
    stats = stats if stats is not None else {}
    stats.update(seen=0, added=0, changed=0, moved=0, removed=0)
    fresh = {}                          # new, unread files by (name, size, date): candidates for being a move
    known = {p: (s, m) for p, s, m in c.execute("SELECT path,size,mtime FROM files")}
    for root in roots:
        errs = []
        before = len(seen)
        walk = [(os.path.dirname(root), [], [os.path.basename(root)])] if os.path.isfile(root) else os.walk(root, onerror=errs.append)
        for dp, dns, fns in walk:
            dns[:] = [d for d in dns if d not in SKIP and not (EXCLUDE and any(x in os.path.join(dp, d).lower() for x in EXCLUDE))]
            for fn in fns:
                if not fn.lower().endswith(VIDEO):
                    continue
                p = os.path.join(dp, fn)
                if EXCLUDE and any(x in p.lower() for x in EXCLUDE):
                    continue
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                seen.add(p)
                if known.get(p) == (st.st_size, int(st.st_mtime)):
                    continue
                status, detail = ("ZERO", "0 bytes") if st.st_size == 0 else \
                    ("TINY", f"only {st.st_size} bytes") if st.st_size < TINY else ("PENDING", "")
                c.execute("INSERT OR REPLACE INTO files(path,size,mtime,first_seen,checked,status,detail,duration) VALUES(?,?,?,?,?,?,?,NULL)",
                          (p, st.st_size, int(st.st_mtime), now, now if status != "PENDING" else None, status, detail))
                if p in known:
                    stats["changed"] += 1
                else:
                    stats["added"] += 1
                    if status == "PENDING":
                        fresh[(fn, st.st_size, int(st.st_mtime))] = p
        c.commit()
        drive = next((r for r in ROOTS if root.startswith(r + "/")), None)      # a folder inside a drive that still lists files can really be empty
        try:
            real_empty = bool(drive) and os.path.isdir(root) and bool(os.listdir(drive))
        except OSError:
            real_empty = False
        if errs or (len(seen) == before and not real_empty):
            bad_roots.append(root)      # unreadable, or a whole drive coming back empty (unmounted?): never treat its files as deleted
    keep = tuple(r for r in roots if r not in bad_roots)
    for p in list(known):
        if p not in seen and p.startswith(keep):
            new = fresh.pop((os.path.basename(p),) + known[p], None)
            old = c.execute("SELECT checked,status,detail,duration,damage FROM files WHERE path=?", (p,)).fetchone() if new else None
            if old and old[1] != "PENDING":                 # moved, and already read: the result goes with it
                c.execute("UPDATE files SET checked=?,status=?,detail=?,duration=?,damage=? WHERE path=?", (*old, new))
                stats["moved"] += 1
                stats["added"] -= 1
            else:
                stats["removed"] += 1
            c.execute("DELETE FROM files WHERE path=?", (p,))
    stats["seen"] = len(seen)
    if not partial:                     # a targeted scan sees one folder only, so it must not rewrite the library-wide list
        setmeta(c, "bad_roots", bad_roots)
    c.commit()
    return bad_roots


PROG = os.path.join(os.path.dirname(DB), "progress")   # live per-file progress written by ffmpeg, read by the dashboard


def _pos(pf):
    """Seconds into the file ffmpeg has read, from its progress file (0 until the first update)."""
    try:
        with open(pf, "rb") as f:
            f.seek(0, 2); f.seek(max(0, f.tell() - 4096))
            m = re.findall(rb"out_time_us=(-?\d+)", f.read())
        return max(int(m[-1]), 0) / 1e6 if m else 0.0
    except OSError:
        return 0.0


def _at(line, now, size, dur):
    """Seconds in for one error. ffmpeg often names the byte offset (at pos N / Element at 0xN), which beats the progress file's last tick."""
    m = re.search(r"at pos (\d+)", line) or re.search(r"[Ee]lement at 0x([0-9a-f]+)", line)
    if m and size and dur:
        off = int(m.group(1), 16 if "0x" in m.group(0) else 10)
        return min(off / size, 1) * dur
    return now


def _ffmpeg(path, pf):
    """Full container+stream read, no decode. -> (exit code, [(message, seconds in when it appeared)], seconds read in all)."""
    p = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-progress", pf, "-stats_period", "0.2", "-i", path, "-map", "0:v", "-map", "0:a?",
                          "-c", "copy", "-f", "null", "-"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    lines = []
    def pump():
        for l in p.stderr:
            if l.strip():
                lines.append((l.strip(), _pos(pf)))
    t = threading.Thread(target=pump, daemon=True)
    t.start()
    try:
        p.wait(timeout=FILE_TIMEOUT)
    except subprocess.TimeoutExpired:
        p.kill(); p.wait()
        raise
    t.join(10)
    return p.returncode, lines, _pos(pf)


def damage_of(errs, rc, dur, reach):
    """How bad a read that failed was. errs = [(message, seconds in)]. -> dict: n errors, first = seconds it plays clean until,
    cut = the file just stops short, sev = minor (plays nearly all the way), partial or severe."""
    n = 0
    for l, _ in errs:
        m = re.match(r"Last message repeated (\d+) times", l)
        n += int(m.group(1)) if m else 1
    cut = any("ended prematurely" in l for l, _ in errs)
    first = errs[0][1] if errs else reach
    clean = min(first, dur) / dur if dur else 0
    sev = "minor" if clean >= .98 else "partial" if clean >= .5 else "severe"
    if n >= 50 and sev == "minor":
        sev = "partial"                  # nearly all of it plays clean, but it is riddled with errors
    return {"n": max(n, 1), "first": round(first), "reach": round(reach), "dur": round(dur or 0), "cut": cut, "sev": sev}


def read_check(path):
    """-> (status, detail, duration, damage). Full container+stream read, no decode. damage is a JSON string for ERROR, else None."""
    try:
        pr = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                             "-of", "json", path], capture_output=True, text=True, timeout=300)
        j = json.loads(pr.stdout or "{}")
        dur = float(j["format"]["duration"])
        if "video" not in [s.get("codec_type") for s in j.get("streams", [])]:
            return "ERROR", "no video stream", dur, None
        os.makedirs(PROG, exist_ok=True)
        pf = os.path.join(PROG, f"{hashlib.md5(path.encode()).hexdigest()[:12]}-{int(dur)}.txt")   # the duration rides in the name
        try:
            rc, lines, reach = _ffmpeg(path, pf)
        finally:
            try: os.unlink(pf)
            except OSError: pass
        size = os.path.getsize(path)
        errs = [(l, _at(l, at, size, dur)) for l, at in lines if BENIGN not in l]
        if rc or errs:
            return "ERROR", ("; ".join(l for l, _ in errs[:3]) or f"ffmpeg exit {rc}")[:300], dur, json.dumps(damage_of(errs, rc, dur, reach))
        return "OK", "", dur, None
    except subprocess.TimeoutExpired:
        return "ERROR", "read timed out", None, None
    except (KeyError, ValueError, OSError) as e:
        return "ERROR", f"unreadable: {e}"[:300], None, None


def check(path, deadline):
    if deadline and time.time() > deadline:
        return None
    r = read_check(path)
    if r[0] == "ERROR":                 # one retry, so an SMB hiccup is not reported as corruption
        time.sleep(RETRY)
        r = read_check(path)
    return path, r


def read_many(c, todo, deadline=None, progress=None):
    """Read files two at a time, round-robin across drives. Commits after every file. -> (done, bytes, queued)."""
    lanes = {}                           # so concurrent reads hit different disks
    for p in todo:
        lanes.setdefault(drive_of(p), []).append(p)
    order = [p for grp in itertools.zip_longest(*lanes.values()) for p in grp if p]
    done = nbytes = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for fut in as_completed([ex.submit(check, p, deadline) for p in order]):   # as they finish, so progress never steps backwards
            res = fut.result()
            if not res:
                continue
            p, r = res
            status, detail, dur = r[:3]
            c.execute("UPDATE files SET status=?,detail=?,duration=?,damage=?,checked=? WHERE path=?", (status, detail, dur, r[3] if len(r) > 3 else None, time.time(), p))
            if status != "OK":
                print(f"file {status}: {p}: {detail}", flush=True)
            nbytes += c.execute("SELECT size FROM files WHERE path=?", (p,)).fetchone()[0] or 0
            done += 1
            c.commit()                   # per file: never hold the write lock across a slow read (the web UI writes too)
            if progress:
                progress(done, len(order), nbytes)
                c.commit()               # progress writes to meta: commit, or the next (slow) read holds the write lock and blocks everyone else
            elif done % 10 == 0:
                print(f"{done}/{len(order)}", flush=True)
    return done, nbytes, len(order)


def scan(deadline_hours):
    lock = open(os.path.join(STATE, "scan.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return print("scan already running")
    c = db()
    started = time.time()
    deadline = started + deadline_hours * 3600 if deadline_hours else None
    inventory(c, [r for r in ROOTS if os.path.isdir(r)])
    todo = [p for (p,) in c.execute("SELECT path FROM files WHERE status='PENDING'")]
    if deadline:                         # weekly run: add the oldest-checked slice
        total = c.execute("SELECT COALESCE(SUM(size),0) FROM files").fetchone()[0]
        budget = total * SLICE
        for p, size in c.execute("SELECT path,size FROM files WHERE status IN('OK','ERROR') ORDER BY checked"):
            if budget <= 0:
                break
            todo.append(p)
            budget -= size
    print(f"{len(todo)} files to read", flush=True)
    done, nbytes, _ = read_many(c, todo, deadline)
    run = {"start": started, "end": time.time(), "read": done, "queued": len(todo), "bytes": nbytes,
           "deadline_hit": bool(deadline and time.time() > deadline), "kind": "weekly" if deadline else "pending-only"}
    setmeta(c, "last_scan", run)
    setmeta(c, "scan_history", (getmeta(c, "scan_history", []) + [run])[-30:])
    bad = c.execute("SELECT COUNT(*) FROM files WHERE status IN('ZERO','TINY','ERROR')").fetchone()[0]
    event(c, "warn" if run["deadline_hit"] else "info", "scan", f"{'Weekly scan' if deadline else 'Scan'} finished{' at its time limit' if run['deadline_hit'] else ''}: {done:,} files read ({nbytes / 1e9:.0f} GB), {bad} problem files in the library")
    c.commit()


# ---------- targeted scans: a drive, a folder or one file, queued from the dashboard ----------
def valid_root(p):
    p = os.path.normpath(str(p))
    if "\x00" in p or not root_of(p):
        raise ValueError("not a media drive path")
    if not os.path.exists(p):
        raise ValueError("path not found")
    return p


def under(root):
    """SQL fragment + args matching root itself or anything below it (no LIKE, so odd characters in names are safe)."""
    return "(path=? OR substr(path,1,?)=?)", (root, len(root) + 1, root + "/")


def targeted(c, root, force):
    started, frag = time.time(), under(root)
    if force:                            # re-read even what is already verified; empty/tiny files are re-judged by size
        c.execute(f"DELETE FROM files WHERE status IN('ZERO','TINY') AND {frag[0]}", frag[1])
        c.execute(f"UPDATE files SET status='PENDING',checked=NULL,detail='',damage=NULL WHERE status IN('OK','ERROR') AND {frag[0]}", frag[1])
        c.commit()
    inventory(c, [root], partial=True)
    todo = [p for (p,) in c.execute(f"SELECT path FROM files WHERE status='PENDING' AND {frag[0]}", frag[1])]
    tb = sum(r[0] or 0 for r in (c.execute("SELECT size FROM files WHERE path=?", (p,)).fetchone() for p in todo))
    state = {"path": root, "force": force, "total": len(todo), "done": 0, "total_bytes": tb, "done_bytes": 0, "started": started, "state": "running"}
    print(f"scan start: {root} (force={force}): {len(todo)} files, {tb / 1e9:.1f} GB to read", flush=True)
    setmeta(c, "targeted", state)
    c.commit()

    def progress(done, total, nb):
        state["done"], state["done_bytes"] = done, nb
        setmeta(c, "targeted", state)
    done, nbytes, _ = read_many(c, todo, progress=progress)
    bad = c.execute(f"SELECT COUNT(*) FROM files WHERE status IN('ZERO','TINY','ERROR') AND {frag[0]}", frag[1]).fetchone()[0]
    state.update(done=done, state="done", end=time.time(), bytes=nbytes, problems=bad)
    print(f"scan done: {root}: {done} files, {nbytes / 1e9:.1f} GB, {bad} problems, {time.time() - started:.0f}s", flush=True)
    event(c, "warn" if bad else "info", "scan", f"Scan of {nice_root(root)}: {done:,} files read, {bad} problems")
    setmeta(c, "targeted", state)
    setmeta(c, "targeted_history", (getmeta(c, "targeted_history", []) + [state])[-10:])
    c.commit()


def refresh_list(c, roots, track=True):
    """Re-walk roots so the list of what exists where matches the drives: new, moved and deleted files. Nothing is read.
    track=False (the nightly task) leaves the Scans page's scan status and history alone: the Tasks page records that run."""
    started, stats = time.time(), {}
    label = shortlabel(roots)
    state = {"path": label, "refresh": True, "roots": roots, "total": 0, "done": 0, "total_bytes": 0, "done_bytes": 0, "started": started, "state": "running"}
    print(f"refresh start: {label}", flush=True)
    if track:
        setmeta(c, "targeted", state)
        c.commit()
    bad = inventory(c, roots, partial=set(roots) != set(ROOTS), stats=stats)
    state.update(state="done", end=time.time(), **stats, unreachable=bad, problems=0, bytes=0)
    print(f"refresh done: {label}: {stats['seen']} files, +{stats['added']} new, {stats['moved']} moved, {stats['changed']} changed, -{stats['removed']} gone"
          + (f", unreachable: {', '.join(bad)}" if bad else "") + f", {time.time() - started:.0f}s", flush=True)
    changed = stats["added"] or stats["moved"] or stats["changed"] or stats["removed"]
    if track or changed or bad:
        event(c, "warn" if bad else "info", "files", f"File list refreshed ({label}): {stats['seen']:,} files, {stats['added']} new, {stats['moved']} moved, {stats['changed']} changed, {stats['removed']} gone" + (f"; couldn't read {', '.join(os.path.basename(u) for u in bad)}" if bad else ""))
    if track:
        setmeta(c, "targeted", state)
        setmeta(c, "targeted_history", (getmeta(c, "targeted_history", []) + [state])[-10:])
    c.commit()
    return state


def shortlabel(roots):
    return roots[0] if len(roots) == 1 else "all drives" if set(roots) == set(ROOTS) else ", ".join(nice_root(r) + ":" for r in roots)


def send_smtp(env, subject, text, fname, csv_text):
    """The report by SMTP, for installs that have no Cloudflare mailer: SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM, SMTP_TO, SMTP_SECURITY=starttls|ssl|none."""
    import smtplib
    from email.message import EmailMessage
    to, sender = env.get("SMTP_TO", ""), env.get("SMTP_FROM") or env.get("SMTP_USER", "")
    if not to or not sender:
        raise RuntimeError("SMTP needs SMTP_TO and SMTP_FROM (or SMTP_USER)")
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, sender, to
    m.set_content(text)
    m.add_attachment(csv_text.encode(), maintype="text", subtype="csv", filename=fname)
    mode = (env.get("SMTP_SECURITY") or "starttls").lower()
    port = int(env.get("SMTP_PORT") or (465 if mode == "ssl" else 587))
    with (smtplib.SMTP_SSL if mode == "ssl" else smtplib.SMTP)(env["SMTP_HOST"], port, timeout=60) as s:
        if mode == "starttls":
            s.starttls()
        if env.get("SMTP_USER"):
            s.login(env["SMTP_USER"], env.get("SMTP_PASSWORD", ""))
        s.send_message(m)
    print(f"report emailed to {to} by SMTP")


def event(c, level, source, message, who=None):
    """Note something worth seeing on the dashboard's Events page. Uses the caller's connection and leaves committing to it, so it never waits on a second writer."""
    try:
        c.execute("INSERT INTO events(ts,level,source,message,who) VALUES(?,?,?,?,?)", (time.time(), level, source, str(message)[:400], who))
    except sqlite3.Error as e:
        print(f"event failed: {e}", flush=True)


# ---------- backups of the state database (scan results, settings, history). Not the API keys: those live in root-only files ----------
BACKUPS = os.path.join(os.path.dirname(DB), "backups")
BACKUP_KEEP = 20
BACKUP_RE = re.compile(r"media-check-\d{8}-\d{6}-(auto|manual|pre-restore)\.db")


def backup_create(kind="auto"):
    """Snapshot the live database with SQLite's own backup (safe while scans are writing), check it, keep the newest BACKUP_KEEP. -> file name"""
    if not os.path.isdir(BACKUPS):
        os.makedirs(BACKUPS)
        os.chmod(BACKUPS, 0o2775)             # the dashboard (group mcweb) makes and deletes backups too
    name = f"media-check-{datetime.now():%Y%m%d-%H%M%S}-{kind}.db"
    tmp = os.path.join(BACKUPS, name + ".tmp")
    src, out = sqlite3.connect(DB, timeout=60), sqlite3.connect(tmp)
    try:
        src.backup(out)
    finally:
        src.close()
        out.close()
    chk = sqlite3.connect(tmp)
    try:
        good = chk.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        chk.close()
    if not good:
        os.unlink(tmp)
        raise RuntimeError("the new backup failed its integrity check")
    os.chmod(tmp, 0o664)
    os.replace(tmp, os.path.join(BACKUPS, name))
    for old in backup_list()[BACKUP_KEEP:]:
        os.unlink(os.path.join(BACKUPS, old["name"]))
    return name


def backup_list():
    out = []
    for n in sorted(os.listdir(BACKUPS), reverse=True) if os.path.isdir(BACKUPS) else []:
        if BACKUP_RE.fullmatch(n):
            st = os.stat(os.path.join(BACKUPS, n))
            out.append({"name": n, "size": st.st_size, "mtime": st.st_mtime, "kind": BACKUP_RE.fullmatch(n)[1]})
    return out


def backup_path(name):
    if not BACKUP_RE.fullmatch(str(name)) or not os.path.isfile(os.path.join(BACKUPS, name)):
        raise ValueError("backup not found")
    return os.path.join(BACKUPS, name)


def backup_restore(name):
    """Put a backup's contents back into the live database. A safety backup of what is there now is taken first. -> that safety backup's name"""
    path = backup_path(name)
    chk = sqlite3.connect(path)
    try:
        if chk.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("that backup is damaged")
        if not {"files", "meta"} <= {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
            raise ValueError("that file isn't a Media check backup")
    finally:
        chk.close()
    safety = backup_create("pre-restore")
    src, dst = sqlite3.connect(path), sqlite3.connect(DB, timeout=60)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return safety


def backup_job(j):
    name = backup_create("auto")
    j["detail"] = f"{name} · {os.path.getsize(os.path.join(BACKUPS, name)) / 1e6:.1f} MB"
    c = db()
    event(c, "info", "backup", f"Daily backup created: {name}")
    c.commit()
    c.close()


@contextlib.contextmanager
def job(name):
    """Record an automatic task's last run (start, end, ok, a short result) for the dashboard's Tasks page. The caller may set j["detail"]."""
    j = {"start": time.time(), "end": None, "ok": True, "detail": ""}
    try:
        yield j
    except BaseException as e:
        j.update(ok=False, detail=f"{type(e).__name__}: {e}"[:200])
        raise
    finally:
        j["end"] = time.time()
        try:
            c = db()
            setmeta(c, f"job:{name}", j)
            if not j["ok"]:
                event(c, "error", "task", f"Task '{name}' failed: {j['detail']}")
            c.commit()
            c.close()
        except Exception as e:                      # a missing record must never fail the task itself
            print(f"job record failed ({name}): {e}", flush=True)


BUSY_UNITS = ("media-initial-scan", "media-scan", "media-scan-now", "media-requests")


def refresh_all(j):
    """Nightly: re-walk every drive so the file list matches what exists where. Skipped while a scan is reading."""
    busy = [u for u in BUSY_UNITS if SYSTEMD and subprocess.run(["systemctl", "is-active", u], capture_output=True, text=True).stdout.strip() in ("active", "activating")]   # the embedded runner never starts a refresh during a scan
    if busy:
        j["detail"] = "skipped: a scan is running"
        print(f"refresh skipped: {', '.join(busy)} running", flush=True)
        return
    st = refresh_list(db(), [r for r in ROOTS if os.path.isdir(r)], track=False)
    bits = [f"{st['added']} new" if st["added"] else "", f"{st['moved']} moved" if st["moved"] else "", f"{st['changed']} changed" if st["changed"] else "", f"{st['removed']} gone" if st["removed"] else ""]
    j["detail"] = f"{st['seen']:,} files · " + (", ".join(b for b in bits if b) or "no changes") + (f" · couldn't reach {', '.join(os.path.basename(u) for u in st['unreachable'])}" if st["unreachable"] else "")


def housekeeping(j):
    """Weekly: drop progress files a killed scan left behind, then compact the database."""
    old = [f for f in glob.glob(os.path.join(PROG, "*")) if time.time() - os.path.getmtime(f) > 86400]
    for f in old:
        os.unlink(f)
    before = os.path.getsize(DB)
    c = db()
    trimmed = c.execute("DELETE FROM events WHERE ts<?", (time.time() - 90 * 86400,)).rowcount
    c.commit()
    c.execute("VACUUM")
    c.close()
    j["detail"] = f"{len(old)} stale progress files removed · {trimmed} old events trimmed · database {before / 1e6:.1f} → {os.path.getsize(DB) / 1e6:.1f} MB"
    print(f"housekeeping: {j['detail']}", flush=True)


def requests():
    lock = open(os.path.join(os.path.dirname(DB), "requests.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return print("requests already being processed")
    c = db()
    while True:
        pending = sorted(glob.glob(f"{REQ}/*.json"))
        if not pending:
            return
        f = pending[0]
        try:
            req = json.load(open(f))
            if req.get("refresh"):
                print(f"request {os.path.basename(f)}: refresh file list {req.get('roots') or req.get('path')}", flush=True)
                refresh_list(c, [valid_root(r) for r in (req.get("roots") or [req["path"]])])
            else:
                print(f"request {os.path.basename(f)}: scan {req.get('path')} (force={bool(req.get('force'))})", flush=True)
                targeted(c, valid_root(req["path"]), bool(req.get("force")))
        except Exception as e:
            print(f"request {os.path.basename(f)} failed: {type(e).__name__}: {e}", flush=True)
            setmeta(c, "targeted", {"path": str(req.get("path", "?")) if isinstance(req, dict) else "?", "state": "failed", "error": str(e)[:200], "end": time.time()})
            c.commit()
        finally:
            os.unlink(f)


# ---------- replace a damaged file through Sonarr / Radarr ----------
ARR_ENV = os.path.join(CONF, "arr.env")
ARR_KEYS = ("SONARR_URL", "SONARR_KEY", "RADARR_URL", "RADARR_KEY")
SEERR_KEYS = ("SEERR_URL", "SEERR_KEY")
MAIL_KEYS = ("MAILER_URL", "MAILER_SECRET", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "SMTP_TO", "SMTP_SECURITY")
ARR_DIR = os.path.join(os.path.dirname(DB), "replace")    # one json per Replace-button press: {"path": ...}
ARR_CAP = 10          # automatic replacements per rolling 24 h
ARR_MIN_FREE = 20e9   # no replacement onto a drive with less free space than this: it would fail the same way
ARR_MIN_AGE = 86400   # auto mode leaves files written in the last day alone (they may still be downloading)
ARR_BRAKE = 8         # auto mode stops for a drive that gained this many problems in a day: a drive or transfer fault, not bad releases
BAD = ("ZERO", "TINY", "ERROR")


class Skip(Exception):
    """A replacement that was declined: a plain-English reason, plus a short code the dashboard groups by."""
    def __init__(self, msg, code="skip"):
        super().__init__(msg)
        self.code = code


def arr_cfg():
    return read_env(ARR_ENV, ARR_KEYS)


_acache = {}    # GETs within one run (a Sonarr series lookup is three calls); any write clears it


def aapi(cfg, kind, method, path, body=None):
    if method == "GET" and (kind, path) in _acache:
        return _acache[(kind, path)]
    req = urllib.request.Request(cfg[kind + "_URL"].rstrip("/") + "/api/v3" + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-Api-Key": cfg[kind + "_KEY"], "Content-Type": "application/json", "User-Agent": "media-check/1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.loads(r.read() or b"null")
    if method == "GET":
        _acache[(kind, path)] = out
    else:
        _acache.clear()
    return out


def arr_find(cfg, path):
    """The Sonarr/Radarr record for this exact file: kind, title, file id, item ids, monitored. Raises Skip if they don't hold it."""
    k = parse_path(path)
    if not k:
        raise Skip("no {tvdb-N} or {tmdb-N} in the folder name", "absent")
    if k[0] == "movie":
        ms = aapi(cfg, "RADARR", "GET", f"/movie?tmdbId={k[1]}")
        mf = ms and ms[0].get("movieFile")
        if not mf or os.path.basename(mf["relativePath"]) != os.path.basename(path):
            raise Skip("Radarr doesn't hold this file", "absent")
        return {"kind": "RADARR", "title": ms[0]["title"], "file_id": mf["id"], "ids": [ms[0]["id"]], "monitored": ms[0]["monitored"], "hist": "movieId"}
    ss = aapi(cfg, "SONARR", "GET", f"/series?tvdbId={k[1]}")
    rel = re.search(r"\{tvdb-\d+\}/(.+)$", path)
    if not ss or not rel:
        raise Skip("Sonarr doesn't know this series", "absent")
    sid = ss[0]["id"]
    fs = [f for f in aapi(cfg, "SONARR", "GET", f"/episodefile?seriesId={sid}") if f["relativePath"] == rel[1]]
    eps = [e for e in aapi(cfg, "SONARR", "GET", f"/episode?seriesId={sid}") if fs and e.get("episodeFileId") == fs[0]["id"]]
    if not eps:
        raise Skip("Sonarr doesn't hold this file", "absent")
    return {"kind": "SONARR", "title": f"{ss[0]['title']} S{eps[0]['seasonNumber']:02d}E{eps[0]['episodeNumber']:02d}", "file_id": fs[0]["id"],
            "ids": [e["id"] for e in eps], "monitored": ss[0]["monitored"] and all(e["monitored"] for e in eps), "hist": "episodeId"}


def host_path(p):
    """Sonarr/Radarr see the drives as /tv/d/... and /movie/k/...; this machine mounts them as /mnt/d/...
    MC_PATH_MAP='/tv=/media/tv,/movies=/media/movies' maps other layouts: the first matching prefix wins (what Sonarr calls it = where it is here)."""
    for pair in filter(None, (x.strip() for x in os.environ.get("MC_PATH_MAP", "").split(","))):
        a, _, b = pair.partition("=")
        if b and (p == a or p.startswith(a.rstrip("/") + "/")):
            return b.rstrip("/") + p[len(a.rstrip("/")):]
    if os.environ.get("MC_PATH_MAP"):
        return p
    return re.sub(r"^/(?:tv|movie)/([a-z])/", r"/mnt/\1/", p)


def plan(c, cfg, path):
    """Everything a replacement would do, or Skip. The preview and the real thing both use it, so 'would replace' can't disagree with what happens.
    First time for an item: delete + search (the release may be fine and the disk at fault). Second time: the release it came from is blocklisted too."""
    r = c.execute("SELECT status FROM files WHERE path=?", (path,)).fetchone()
    if not r or r[0] not in BAD:
        raise Skip("not a damaged file in the scan", "notbad")
    f = arr_find(cfg, path)
    name = "Radarr" if f["kind"] == "RADARR" else "Sonarr"
    if not f["monitored"]:
        raise Skip(f"not monitored in {name}, so it wouldn't be searched for", "unmonitored")
    d = drive_of(path)
    free = shutil.disk_usage(root_of(path) or os.path.dirname(path)).free
    if free < ARR_MIN_FREE:
        raise Skip(f"only {free / 1e9:.0f} GB free on {d.upper()}: a replacement could fail the same way", "space")
    done = c.execute("SELECT COUNT(*) FROM replacements WHERE kind=? AND item_id=? AND result='replaced'", (f["kind"], f["ids"][0])).fetchone()[0]
    release = None
    if done >= 1:
        h = aapi(cfg, f["kind"], "GET", f"/history?{f['hist']}={f['ids'][0]}&pageSize=20&sortKey=date&sortDirection=descending")
        g = next((x for x in h.get("records", []) if str(x.get("eventType")).lower() == "grabbed"), None)
        release = g and {"id": g["id"], "title": str(g.get("sourceTitle") or "")[:90]}
    recycle = aapi(cfg, f["kind"], "GET", "/config/mediamanagement").get("recycleBin") or ""
    steps = [f"Delete the file from {name}" + (f" (it goes to {name}'s recycle bin first, so no space is freed straight away)" if recycle else "")]
    if release:
        steps.append("Blocklist the release it came from" + (f": {release['title']}" if release["title"] else ""))
    steps.append(f"Search {name} for a new copy")
    return {**f, "name": name, "done": done, "release": release, "recycle": recycle, "steps": steps}


def seerr_note(c, path, text, resolve=False):
    """Tell anyone following a Seerr issue about this file, and optionally close it (only while the Seerr link is live).
    Commenting and resolving are separate switches, and one failing doesn't stop the other."""
    if not getmeta(c, "seerr_live", False):
        return
    try:
        scfg = seerr_cfg()
        issues = [i for (i,) in c.execute("SELECT DISTINCT issue_id FROM seerr_links WHERE path=? AND issue_id>0", (path,)).fetchall()]
    except Exception as e:
        print("seerr note failed:", e, flush=True)
        return
    for iid in issues:
        for do, call in ((getmeta(c, "seerr_comment", True), ("comment", {"message": text})),
                         (resolve and getmeta(c, "seerr_resolve", True), ("resolved", None))):
            try:
                if do:
                    sapi(scfg, "POST", f"/issue/{iid}/{call[0]}", call[1])
                    print(f"seerr: {call[0]} on issue {iid} ({path})", flush=True)
                    event(c, "info", "seerr", f"{'Commented on' if call[0] == 'comment' else 'Resolved'} Seerr issue #{iid} ({nice_name(path)})")
            except Exception as e:
                print(f"seerr {call[0]} on issue {iid} failed:", e, flush=True)


def search_cmd(kind, ids):
    return {"name": "MoviesSearch", "movieIds": ids} if kind == "RADARR" else {"name": "EpisodeSearch", "episodeIds": ids}


def replace_file(c, cfg, path, how):
    """Delete one damaged file through Sonarr/Radarr and ask for a new copy. Returns the title; raises Skip if declined."""
    p = plan(c, cfg, path)
    if how == "auto" and p["done"] >= 2:
        raise Skip("already replaced twice and still damaged: needs a look", "attempts")
    if p["release"]:                     # the same release came back bad: stop it being grabbed again
        aapi(cfg, p["kind"], "POST", f"/history/failed/{p['release']['id']}")
    aapi(cfg, p["kind"], "DELETE", f"/{'moviefile' if p['kind'] == 'RADARR' else 'episodefile'}/{p['file_id']}")
    aapi(cfg, p["kind"], "POST", "/command", search_cmd(p["kind"], p["ids"]))
    now = time.time()
    c.execute("DELETE FROM files WHERE path=?", (path,))
    c.execute("INSERT INTO replacements(at,path,title,kind,item_id,how,blocklisted,result,state,detail,updated,searched,retries) VALUES(?,?,?,?,?,?,?,'replaced','searching','Asked for a new copy',?,?,0)",
              (now, path, p["title"], p["kind"], p["ids"][0], how, 1 if p["release"] else 0, now, now))
    c.commit()
    print(f"replace ({how}): {p['title']} [{p['name']}]: deleted file {p['file_id']}, " + ("blocklisted the release, " if p["release"] else "") + "searched for a new copy", flush=True)
    event(c, "info", "replace", f"Replacement requested ({how}): {p['title']} — deleted the file and searched for a new copy")
    seerr_note(c, path, say_replace_asked(path))
    return p["title"]


FINAL = ("verified", "bad", "gave up")
RESEARCH_EVERY, RESEARCH_MAX, GIVE_UP = 6 * 3600, 4, 7 * 86400


def replace_track(c, cfg):
    """Follow each replacement to the end: searching -> downloading -> imported -> verified (or bad / no release / gave up).
    The scan is asked to read the new file the moment it is imported."""
    now = time.time()
    rows = c.execute("SELECT id,at,path,kind,item_id,COALESCE(state,'searching'),COALESCE(detail,''),COALESCE(retries,0),COALESCE(searched,at),new_path,COALESCE(updated,at) FROM replacements "
                     "WHERE result='replaced' AND COALESCE(state,'searching') NOT IN ('verified','bad','gave up')").fetchall()
    queues = {}
    for kind in {r[3] for r in rows}:
        key = "movieId" if kind == "RADARR" else "episodeId"
        queues[kind] = {x.get(key): x for x in aapi(cfg, kind, "GET", "/queue?page=1&pageSize=200").get("records", [])}
    for rid, at, path, kind, item, state, detail, retries, searched, newp, upd in rows:
        st, det, name = state, detail, "Radarr" if kind == "RADARR" else "Sonarr"
        try:
            if kind == "RADARR":
                it = aapi(cfg, kind, "GET", f"/movie/{item}")
                mf = it.get("movieFile") if it.get("hasFile") else None
            else:
                it = aapi(cfg, kind, "GET", f"/episode/{item}")
                mf = aapi(cfg, kind, "GET", f"/episodefile/{it['episodeFileId']}") if it.get("hasFile") and it.get("episodeFileId") else None
            if mf:
                newp = host_path(mf.get("path") or "") or newp
                q = ((mf.get("quality") or {}).get("quality") or {}).get("name", "")
                what = f"{(mf.get('size') or 0) / 1e9:.1f} GB" + (f" {q}" if q else "")
                f = c.execute("SELECT status FROM files WHERE path=?", (newp,)).fetchone()
                if f and f[0] == "OK":
                    st, det = "verified", f"{what}, read cleanly"
                elif f and f[0] in BAD:
                    st, det = "bad", f"{what}, but the new copy is damaged too"
                else:
                    if st != "imported" and newp:       # ask the scan to read it now
                        os.makedirs(REQ, exist_ok=True)
                        with open(f"{REQ}/{int(now)}-replace{rid}.json", "w") as fh:
                            json.dump({"path": newp, "force": False}, fh)
                        kick("media-requests")
                    st, det = "imported", f"{what}, waiting to be checked"
            elif item in queues.get(kind, {}):
                x = queues[kind][item]
                size, left = x.get("size") or 0, x.get("sizeleft") or 0
                pct = f"{(1 - left / size) * 100:.0f}% of {size / 1e9:.1f} GB" if size else ""
                msg = x.get("errorMessage") or next((m for s_ in x.get("statusMessages") or [] for m in s_.get("messages") or []), "")
                st, det = "downloading", " · ".join(v for v in (pct, str(x.get("status") or ""), str(msg)[:120]) if v)
            else:
                age = now - searched
                if age > RESEARCH_EVERY and retries < RESEARCH_MAX:
                    aapi(cfg, kind, "POST", "/command", search_cmd(kind, [item]))
                    retries, searched = retries + 1, now
                    st, det = "no release", f"No release found yet. Searched again ({retries} of {RESEARCH_MAX})."
                elif now - at > GIVE_UP:
                    st, det = "gave up", f"No release turned up in a week. Check the indexers in {name}."
                elif age > 1800:
                    st, det = "no release", st == "no release" and det or f"No release found yet. {name} will be searched again in a few hours."
                else:
                    st = "searching"
        except Exception as e:
            print(f"track {rid}: {type(e).__name__}: {e}", flush=True)
            continue
        if st != state:
            print(f"replacement {rid} ({path}): {state} -> {st}: {det}", flush=True)
            if st in FINAL:
                event(c, {"verified": "info", "bad": "warn"}.get(st, "error"), "replace", f"Replacement {st}: {nice_name(path)} — {det}")
        c.execute("UPDATE replacements SET state=?,detail=?,new_path=?,retries=?,searched=?,updated=? WHERE id=?",
                  (st, det, newp, retries, searched, now if (st, det) != (state, detail) else upd, rid))
        if st != state and st == "verified":
            seerr_note(c, path, say_replaced(path), resolve=True)
        elif st != state and st == "bad":
            seerr_note(c, path, say_replaced_bad(path))
    c.commit()


def arr_slugs(c, cfg):
    """Sonarr's page for a show is /series/<its own slug>, which can't be worked out from the name, so keep a {tvdb id: slug} map (refreshed hourly) for the Open in Sonarr button."""
    if time.time() - getmeta(c, "sonarr_slugs_at", 0) < 3600:
        return
    try:
        setmeta(c, "sonarr_slugs", {str(s["tvdbId"]): s["titleSlug"] for s in aapi(cfg, "SONARR", "GET", "/series") if s.get("tvdbId") and s.get("titleSlug")})
        setmeta(c, "sonarr_slugs_at", time.time())
        c.commit()
    except (OSError, ValueError, KeyError) as e:
        print("sonarr slug refresh failed:", e, flush=True)


def replace_run():
    lock = open(os.path.join(os.path.dirname(DB), "replace.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return print("replace already running")
    c = db()
    try:
        cfg = arr_cfg()
    except OSError:
        return print("no arr.env: Sonarr/Radarr not set up")
    os.makedirs(ARR_DIR, exist_ok=True)
    arr_slugs(c, cfg)

    def log_skip(path, why, how):
        print(f"replace skipped ({how}): {path}: {why}", flush=True)
        c.execute("INSERT INTO replacements(at,path,title,kind,item_id,how,blocklisted,result) VALUES(?,?,?,?,?,?,0,?)", (time.time(), path, os.path.basename(path)[:80], "", 0, how, "skipped: " + why))
        c.commit()
    while True:                          # Replace-button requests first
        reqs = sorted(glob.glob(ARR_DIR + "/*.json"))
        if not reqs:
            break
        for f in reqs:
            path = "?"
            try:
                path = json.load(open(f))["path"]
                print("replaced:", replace_file(c, cfg, path, "button"), flush=True)
            except Skip as e:
                log_skip(path, str(e), "button")
            except Exception as e:
                log_skip(path, f"error: {type(e).__name__}: {e}"[:150], "button")
            finally:
                os.unlink(f)
    now, auto = time.time(), bool(getmeta(c, "arr_auto", False))
    used = c.execute("SELECT COUNT(*) FROM replacements WHERE how='auto' AND result='replaced' AND at>?", (now - 86400,)).fetchone()[0]
    braked = {d for d, n in c.execute("SELECT drive(path),COUNT(*) FROM files WHERE status IN('ZERO','TINY','ERROR') AND checked>? GROUP BY 1", (now - 86400,)) if n >= ARR_BRAKE}
    cand = c.execute("SELECT path,status,detail,size,mtime,checked FROM files WHERE status IN('ZERO','TINY','ERROR') ORDER BY (detail LIKE 'read timed out%'),checked LIMIT 150").fetchall()
    preview = []
    for path, st, detail, size, mtime, checked in cand:
        d = drive_of(path)
        item = {"path": path, "status": st, "detail": (detail or "")[:160], "size": size, "drive": d, "mtime": mtime, "checked": checked,
                "title": os.path.basename(path)[:80], "kind": "", "attempts": 0, "blocklist": False, "steps": [], "code": "ready", "action": ""}
        try:
            p = plan(c, cfg, path)
            item.update(title=p["title"], kind=p["name"], attempts=p["done"], blocklist=bool(p["release"]), steps=p["steps"])
            held = (("timeout", "the read timed out, which isn't damage: re-check the file first") if (detail or "").startswith("read timed out") else
                    ("new", f"written under {ARR_MIN_AGE / 3600:.0f} hours ago, so it may still be downloading") if mtime >= now - ARR_MIN_AGE else
                    ("wait", "checked under an hour ago: waiting in case it was a blip") if (checked or 0) > now - 3600 else
                    ("brake", f"drive brake: {d.upper()} gained {ARR_BRAKE}+ problems in a day, which looks like a drive or transfer fault, so check it first") if d in braked else
                    ("attempts", "already replaced twice and still damaged: needs a look") if p["done"] >= 2 else
                    ("cap", f"daily limit of {ARR_CAP} reached") if auto and used >= ARR_CAP else None)
            if held:
                item["code"], item["action"] = held
            elif auto:
                title = replace_file(c, cfg, path, "auto")
                used += 1
                print("auto-replaced:", title, flush=True)
                continue
        except Skip as e:
            item["code"], item["action"] = e.code, str(e)
        except Exception as e:
            item["code"], item["action"] = "error", f"error: {type(e).__name__}"
        preview.append(item)
    try:
        replace_track(c, cfg)
    except Exception as e:
        print("tracking failed:", type(e).__name__, e, flush=True)
    open_n = c.execute("SELECT COUNT(*) FROM replacements WHERE result='replaced' AND COALESCE(state,'searching') NOT IN ('verified','bad','gave up')").fetchone()[0]
    setmeta(c, "arr_preview", preview)
    setmeta(c, "arr_run", {"at": now, "auto": auto, "used": used, "open": open_n})
    c.commit()


# ---------- schedules: drive/folder scans on chosen days, queued like a manual targeted scan ----------
def last_due(days, at, now):
    """Most recent occurrence (epoch) of 'on these weekdays at HH:MM' that is not in the future, looking back 8 days."""
    h, m = map(int, at.split(":"))
    for back in range(8):
        d = datetime.fromtimestamp(now) - __import__("datetime").timedelta(days=back)
        if d.weekday() in days:
            t = d.replace(hour=h, minute=m, second=0, microsecond=0).timestamp()
            if t <= now:
                return t
    return None


def schedule_tick():
    c, now, queued = db(), time.time(), False
    os.makedirs(REQ, exist_ok=True)
    for sid, path, force, days, at, last in c.execute("SELECT id,path,force,days,at,COALESCE(last_run,created) FROM schedules WHERE enabled=1").fetchall():
        due = last_due(json.loads(days), at, now)
        if due and due > last:
            open(f"{REQ}/{int(now)}-sched{sid}.json", "w").write(json.dumps({"path": path, "force": bool(force)}))
            c.execute("UPDATE schedules SET last_run=? WHERE id=?", (now, sid))
            c.commit()
            queued = True
    if queued:                           # a scan that is already running picks the new request up in its loop
        kick("media-requests")


# ---------- Seerr link: reported issue -> re-read that file; newly found problem -> open an issue ----------
def nice_name(p):
    """How a person would say which file: 'Tenet (2020)' or 'season 1, episode 3 of Dexter: Original Sin (2024)'."""
    kind, _, se, ep = parse_path(p)
    return (f"season {se}, episode {ep} of " if kind == "tv" and ep else "") + title_of(p)


def short_name(p):
    """Just the episode, for a list under a sentence that already names the show."""
    kind, _, se, ep = parse_path(p)
    return f"Season {se}, episode {ep}" if kind == "tv" and ep else title_of(p)


def plain_problem(st, d=""):
    """-> (what is wrong in plain words, sure). The scanner's own wording (ffmpeg messages, status codes) never goes to a person."""
    d = (d or "").lower()
    if st == "ZERO":
        return "the file is completely empty, so the download never finished", True
    if st == "TINY":
        return "only a tiny piece of the file was saved, so it is cut short", True
    if "timed out" in d:
        return "the checker couldn't finish reading it just now (the storage was slow to respond)", False
    if "ended prematurely" in d or "end of file" in d or "truncated" in d:
        return "the file stops partway through, so the download was cut short", True
    if "no video" in d:
        return "the file doesn't contain any video", True
    if "unreadable" in d or "no such file" in d or "permission" in d:
        return "the file couldn't be opened", True
    return "part of the file is damaged", True


def span_text(sec):
    """Seconds -> 'about 45 minutes' / 'about 2 h 20 min', for people."""
    m = max(round(sec / 60), 0)
    return "under a minute" if m < 1 else f"{m} minutes" if m < 60 else f"{m // 60} h {m % 60:02d} min"


def playable_note(c, path):
    """One plain sentence on how much of a damaged file should still play, or '' when it wasn't measured."""
    r = c.execute("SELECT damage FROM files WHERE path=?", (path,)).fetchone()
    try:
        d = json.loads(r[0]) if r and r[0] else None
    except ValueError:
        d = None
    if not d or not d.get("dur"):
        return ""
    if d["cut"]:
        return f"As far as we can tell, the first {span_text(d['first'])} of its {span_text(d['dur'])} should play before it stops. "
    if d["sev"] == "minor":
        return "Nearly all of it should play fine, with a rough patch close to the end. "
    return f"As far as we can tell, it should play normally for the first {span_text(d['first'])} of {span_text(d['dur'])}, then may glitch or stop. "


NEXT_STEPS = "A replacement copy needs to be downloaded, and this issue will stay open until a good copy is in place."


def say_fine(res):
    what = nice_name(res[0][0]) if len(res) == 1 else f"{len(res)} files for {title_of(res[0][0])}"
    return (f"Thanks for letting us know! We've just checked {what} and the file itself is in good shape: it's complete and isn't damaged. "
            "If it still isn't playing properly, the cause is most likely on the viewing side, such as the app or device, the subtitle or audio track, or a slow connection. "
            "Try a different device or app, switch the audio or subtitle track, or lower the streaming quality. "
            "If it keeps happening, tell us here what you were watching on and what went wrong (buffering, no sound, wrong subtitles and so on).")


def say_problem(bad, total, note=""):
    if len(bad) == 1 and total == 1:
        why, sure = plain_problem(bad[0][1], bad[0][2])
        what = nice_name(bad[0][0])
        if not sure:
            return (f"Thanks for letting us know! We tried to check {what}, but {why}. That doesn't necessarily mean anything is wrong with it. "
                    "Please try it again a little later, and tell us here if it still doesn't work.")
        return f"Thanks for letting us know! We've just checked {what} and found a real problem: {why}. That is very likely what you ran into. {note}{NEXT_STEPS}"
    lines = [f"- {short_name(p)}: {plain_problem(st, d)[0]}" for p, st, d, *_ in bad[:5]] + ([f"- and {len(bad) - 5} more"] if len(bad) > 5 else [])
    return (f"Thanks for letting us know! We've just checked {total} files for {title_of(bad[0][0])} and {len(bad)} of them have a problem:\n" + "\n".join(lines) + f"\n\n{NEXT_STEPS}")


def say_missing():
    return ("Thanks for letting us know! We couldn't find that file in the library right now. It might still be downloading, or it may have been moved. "
            "Please try again a little later, and tell us here if it's still missing.")


def say_opened(p, st, d, n, note=""):
    return (f"While checking the library we noticed a problem with {nice_name(p)}: {plain_problem(st, d)[0]}. "
            "It may not play properly, or at all, until a fresh copy is downloaded. " + note.strip() + (f" {n} files for this title are affected." if n > 1 else "") +
            " There's nothing you need to do. This issue will stay open until a good copy is in place.")


def say_replace_asked(p):
    return (f"Good news: a fresh copy of {nice_name(p)} has been requested. The damaged copy has been removed, so it won't be available to watch until the new one arrives. "
            "How long that takes depends on what's available to download. We'll update this issue as soon as it's here.")


def say_replaced(p):
    return (f"All sorted! A new copy of {nice_name(p)} has been downloaded and checked, and it's in good shape. It should play normally now. "
            "If you still have trouble, reopen this issue and tell us what you see. We're marking this one as resolved.")


def say_replaced_bad(p):
    return (f"A new copy of {nice_name(p)} was downloaded, but when we checked it, it had a problem too. "
            "We'll need to try again, so this issue stays open until there's a good copy.")


def seerr_cfg():
    return read_env(SEERR_ENV, SEERR_KEYS)


def sapi(cfg, method, path, body=None):
    req = urllib.request.Request(cfg["SEERR_URL"].rstrip("/") + "/api/v1" + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-Api-Key": cfg["SEERR_KEY"], "Content-Type": "application/json", "User-Agent": "media-check/1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


TV_TMDB = {}    # tvdb id -> tmdb id for the shows Seerr knows, filled by media_index and kept for the dashboard's "Open in Seerr" links


def media_index(cfg):
    by_tmdb, by_tvdb, by_id, skip = {}, {}, {}, 0
    TV_TMDB.clear()
    while True:
        d = sapi(cfg, "GET", f"/media?take=100&skip={skip}&filter=all")
        for m in d["results"]:
            by_id[m["id"]] = m
            if m.get("mediaType") == "movie" and m.get("tmdbId"):
                by_tmdb[m["tmdbId"]] = m["id"]
            elif m.get("mediaType") == "tv" and m.get("tvdbId"):
                by_tvdb[m["tvdbId"]] = m["id"]
                if m.get("tmdbId"):
                    TV_TMDB[m["tvdbId"]] = m["tmdbId"]
        skip += 100
        if skip >= d["pageInfo"]["results"]:
            return by_tmdb, by_tvdb, by_id


def title_of(p):
    """'Show (2021)' from .../Show (2021) {tvdb-1}/Season 01/file.mkv: the folder carrying the id tag, tag removed."""
    m = re.search(r"\{(?:tmdb|tvdb)-\d+\}", p)
    return re.sub(r"\s*\{(?:tmdb|tvdb)-\d+\}", "", os.path.basename(p[:m.end()]) if m else os.path.basename(os.path.dirname(p)))


def parse_path(p):
    """-> ('movie'|'tv', external id, season, episode) from the {tmdb-N}/{tvdb-N} folder tag and SxxExx in the file name."""
    m = re.search(r"\{tmdb-(\d+)\}", p)
    t = re.search(r"\{tvdb-(\d+)\}", p)
    e = re.search(r"S(\d+)E(\d+)", os.path.basename(p), re.I)
    if t:
        return "tv", int(t[1]), int(e[1]) if e else 0, int(e[2]) if e else 0
    if m:
        return "movie", int(m[1]), 0, 0
    return None


def files_for_issue(c, media, season, episode):
    tag = "{tmdb-%d}" % media["tmdbId"] if media["mediaType"] == "movie" else "{tvdb-%d}" % (media.get("tvdbId") or 0)
    out = []
    for (p,) in c.execute("SELECT path FROM files WHERE instr(path,?)>0 ORDER BY path", (tag,)):
        if media["mediaType"] == "tv" and (season or episode):
            e = re.search(r"S(\d+)E(\d+)", os.path.basename(p), re.I)
            if not e or (season and int(e[1]) != season) or (episode and int(e[2]) != episode):
                continue
        out.append(p)
    return out


def refresh_for(c, media):
    """The scan database can be days old, so look on disk for this title's folder(s) and bring them up to date before matching."""
    tag = "{tmdb-%d}" % media["tmdbId"] if media["mediaType"] == "movie" else "{tvdb-%d}" % (media.get("tvdbId") or 0)
    found = {p[:p.index(tag) + len(tag)] for (p,) in c.execute("SELECT path FROM files WHERE instr(path,?)>0", (tag,))}
    def walk(d, depth):
        try:
            for e in os.scandir(d):
                if not e.is_dir():
                    continue
                if tag in e.name:
                    found.add(e.path)
                elif depth < 3:
                    walk(e.path, depth + 1)
        except OSError:
            pass
    for r in ROOTS:                      # root/<title>, root/Plex/<library>/<title>, root/<library>/<title>: the tagged folder wins wherever it is
        walk(r, 1)
    if found:
        inventory(c, sorted(found), partial=True)


def seerr_sync(dry=False):
    lock = open(os.path.join(os.path.dirname(DB), "seerr.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return lock.close()
    try:
        return _seerr_sync(dry)
    finally:
        lock.close()                     # release now, not whenever the frame is freed (matters when it's called twice in one process)


def _seerr_sync(dry):
    c = db()
    live = bool(getmeta(c, "seerr_live", False)) and not dry
    comment_on, auto_open = bool(getmeta(c, "seerr_comment", True)), bool(getmeta(c, "seerr_auto_open", True))
    status = {"last_sync": time.time(), "live": live, "ok": True, "error": ""}
    try:
        cfg = seerr_cfg()
        status["public_url"] = conf(c, "seerr_url") or cfg.get("SEERR_PUBLIC") or cfg.get("SEERR_URL", "")
        by_tmdb, by_tvdb, by_id = media_index(cfg)
        setmeta(c, "seerr_tv_tmdb", TV_TMDB)
        opened = sapi(cfg, "GET", "/issue?take=100&filter=open&sort=added")["results"]
        first = getmeta(c, "seerr_started") is None
        ours = {r[0] for r in c.execute("SELECT issue_id FROM seerr_links WHERE issue_id>0")}
        seen = {r[0] for r in c.execute("SELECT issue_id FROM seerr_seen")}

        # A: someone reported an issue -> re-read the file(s) now
        for i in opened:
            if i["id"] in seen or i["id"] in ours:
                continue
            if first:                    # issues that already existed before the link was switched on are left alone
                c.execute("INSERT OR IGNORE INTO seerr_seen VALUES(?,?,?)", (i["id"], time.time(), "existed before the link started"))
                continue
            m = i["media"]
            refresh_for(c, m)
            paths = files_for_issue(c, m, i.get("problemSeason") or 0, i.get("problemEpisode") or 0)[:25]
            if not paths:
                if live and comment_on:
                    sapi(cfg, "POST", f"/issue/{i['id']}/comment", {"message": say_missing()})
                c.execute("INSERT OR IGNORE INTO seerr_seen VALUES(?,?,?)", (i["id"], time.time(), "file not found on disk" + ("" if live and comment_on else " (not posted)")))
                continue
            qs = ",".join("?" * len(paths))
            c.execute(f"UPDATE files SET status='PENDING',checked=NULL,detail='',damage=NULL WHERE path IN({qs}) AND status NOT IN('ZERO','TINY')", paths)
            c.commit()
            read_many(c, [p for (p,) in c.execute(f"SELECT path FROM files WHERE status='PENDING' AND path IN({qs})", paths)])
            res = c.execute(f"SELECT path,status,detail,size,duration FROM files WHERE path IN({qs})", paths).fetchall()
            bad = [r for r in res if r[1] != "OK"]
            for r in bad:
                c.execute("INSERT OR IGNORE INTO seerr_links VALUES(?,?,?,?)", (r[0], i["id"], time.time(), "reported"))
            if bad:
                msg = say_problem(bad, len(res), playable_note(c, bad[0][0]) if len(bad) == 1 and len(res) == 1 else "")
            else:
                msg = say_fine(res)
            if live and comment_on:
                sapi(cfg, "POST", f"/issue/{i['id']}/comment", {"message": msg})
            who = title_of(paths[0]) + (f" S{i.get('problemSeason')}E{i.get('problemEpisode')}" if i.get("problemSeason") else "")
            c.execute("INSERT OR REPLACE INTO seerr_seen VALUES(?,?,?)", (i["id"], time.time(), ("problem found" if bad else "file OK") + " · " + who + ("" if live and comment_on else " (not posted)")))
            c.commit()

        # B: the scan found a problem -> open an issue (once per movie / episode)
        if first:                        # the backlog that exists today is recorded, not announced
            c.execute("INSERT OR IGNORE INTO seerr_links SELECT path,0,?,'baseline' FROM files WHERE status IN('ZERO','TINY','ERROR')", (time.time(),))
            setmeta(c, "seerr_started", time.time())
        if getmeta(c, "seerr_backlog_open"):
            c.execute("DELETE FROM seerr_links WHERE note='baseline'")
            setmeta(c, "seerr_backlog_open", False)
        c.commit()
        groups = {}
        for p, st, d in c.execute("SELECT path,status,detail FROM files WHERE status IN('ZERO','TINY','ERROR') AND path NOT IN(SELECT path FROM seerr_links) ORDER BY path"):
            if st == "ERROR" and d.startswith("read timed out"):
                continue                 # a slow share, not a damaged file: not worth an issue
            k = parse_path(p)
            if not k:
                c.execute("INSERT OR IGNORE INTO seerr_links VALUES(?,?,?,?)", (p, 0, time.time(), "no id in folder name"))
                continue
            mid = (by_tmdb if k[0] == "movie" else by_tvdb).get(k[1])
            if not mid:
                c.execute("INSERT OR IGNORE INTO seerr_links VALUES(?,?,?,?)", (p, 0, time.time(), "not in Seerr"))
                continue
            groups.setdefault((mid, k[2], k[3]), []).append((p, st, d))
        made, preview = 0, []
        for (mid, season, ep), items in groups.items():
            have = next((i for i in opened if i["media"]["id"] == mid and (i.get("problemSeason") or 0) == season and (i.get("problemEpisode") or 0) == ep), None)
            if have:
                for p, _, _ in items:
                    c.execute("INSERT OR IGNORE INTO seerr_links VALUES(?,?,?,?)", (p, have["id"], time.time(), "existing issue"))
                continue
            p, st, d = items[0]
            entry = {"name": title_of(p), "season": season, "episode": ep, "status": st, "files": len(items), "path": p}
            preview.append(entry)
            if not auto_open or made >= 10:
                continue                 # pace: the rest go out on the next run
            entry["done"] = True
            msg = say_opened(p, st, d, len(items), playable_note(c, p))
            if live:
                body = {"issueType": 1, "message": msg, "mediaId": mid}
                if by_id[mid]["mediaType"] == "tv":
                    body.update(problemSeason=season, problemEpisode=ep)
                new = sapi(cfg, "POST", "/issue", body)["id"]
                print(f"seerr: opened issue {new} for {items[0][0]}", flush=True)
                event(c, "info", "seerr", f"Opened Seerr issue #{new} for {nice_name(items[0][0])}")
                for q, _, _ in items:
                    c.execute("INSERT OR IGNORE INTO seerr_links VALUES(?,?,?,?)", (q, new, time.time(), "opened by media-check"))
                made += 1
            else:
                entry.pop("done", None)
                print(f"dry run: would open an issue for {os.path.basename(p)}", flush=True)
        setmeta(c, "seerr_preview", [e for e in preview if not e.get("done")][:100])
        c.commit()
    except Exception as e:
        status.update(ok=False, error=f"{type(e).__name__}: {e}"[:200])
    setmeta(c, "seerr_status", status)
    c.commit()


def fmt_t(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""


def report(send):
    c = db()
    rows = c.execute("SELECT status,path,size,duration,first_seen,checked,detail,damage FROM files WHERE status NOT IN('OK','PENDING') "
                     "ORDER BY status,path").fetchall()
    bad = getmeta(c, "bad_roots", [])
    counts = dict(c.execute("SELECT status,COUNT(*) FROM files GROUP BY status").fetchall())
    total_files, total_b = c.execute("SELECT COUNT(*),COALESCE(SUM(size),0) FROM files").fetchone()
    pending = counts.get("PENDING", 0)
    cur = {r[1] for r in rows}
    prev = set(getmeta(c, "last_problems", []))
    new, fixed = sorted(cur - prev), sorted(prev - cur)
    ls = getmeta(c, "last_scan")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["status", "drive", "path", "size_bytes", "duration_s", "first_seen", "last_checked", "detail", "new_this_week", "severity", "plays_clean_until", "error_count"])
    for st, p, size, dur, fs, ck, det, dmg in rows:
        d = json.loads(dmg) if dmg else {}
        w.writerow([st, drive_of(p).upper(), rel(p), size, round(dur) if dur else "", fmt_t(fs), fmt_t(ck), det, "yes" if p in new else "",
                    d.get("sev", "severe" if st in ("ZERO", "TINY") else ""), f"{d['first'] // 60}:{d['first'] % 60:02d}" if d else "", d.get("n", "")])
    for r in bad:
        w.writerow(["DRIVE_UNREACHABLE", label_of(r).upper(), r, "", "", "", "", "share unreadable or empty, its files were not checked", "yes"])
    n = len(rows) + len(bad)
    lines = [f"Media check, {datetime.now():%A %d %B %Y}", "",
             f"Problems: {n}  (new since last report: {len(new)}, resolved: {len(fixed)})",
             "  " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()) if k != "OK") if n or pending else "  none",
             f"Library: {total_files} video files, {total_b / 1e12:.1f} TB, {counts.get('OK', 0)} verified OK"]
    if pending:
        lines.append(f"Not yet fully read: {pending} files ({100 * (1 - pending / max(total_files, 1)):.0f}% of the library checked). "
                     "The first full scan is still running; this report will fill in as it finishes.")
    if ls:
        lines.append(f"Last scan: {fmt_t(ls['start'])} to {fmt_t(ls['end'])}, read {ls['read']} files ({ls['bytes'] / 1e9:.0f} GB)"
                     + (", stopped at its time limit" if ls["deadline_hit"] else ""))
    if bad:
        lines += ["", "Unreachable shares: " + ", ".join(bad)]
    for title, items in (("NEW problems", new), ("RESOLVED", fixed)):
        if items:
            lines += ["", title + (f" (first 25 of {len(items)})" if len(items) > 25 else "") + ":"] + ["  " + rel(p) for p in items[:25]]
    subject = f"Media check: {'all clear' if not n else f'{n} problem' + ('s' if n != 1 else '')}" + (f" ({len(new)} new)" if new else "") + f" - {datetime.now():%d %b}"
    text = "\n".join(lines)
    fname = f"media-check-{datetime.now():%Y-%m-%d}.csv"
    os.makedirs(REPORTS, exist_ok=True)
    open(os.path.join(REPORTS, fname), "w").write(buf.getvalue())
    if not send:
        return print(subject, "\n", text, "\n\n", buf.getvalue()[:1500])
    env = read_env(ENV, MAIL_KEYS)
    if env.get("SMTP_HOST"):
        send_smtp(env, subject, text, fname, buf.getvalue())
    else:
        req = urllib.request.Request(env["MAILER_URL"], json.dumps({"subject": subject, "text": text, "filename": fname, "csv": buf.getvalue()}).encode(),
                                     {"authorization": "Bearer " + env["MAILER_SECRET"], "content-type": "application/json", "user-agent": "media-check/1"})
        print(urllib.request.urlopen(req, timeout=60).read().decode())     # raises on non-2xx, so a failed send fails the unit
    setmeta(c, "last_problems", sorted(cur))
    c.commit()


TIMERS = {"media-scan": ("scan_day", "scan_time"), "media-report": ("report_day", "report_time")}


def timer_dropins(c):
    return {u: f"[Timer]\nOnCalendar=\nOnCalendar={conf(c, dk).capitalize()} *-*-* {conf(c, tk)}:00\n" for u, (dk, tk) in TIMERS.items()}


def apply_schedule():
    """Root only (media-apply.service): write the timers' OnCalendar from the saved settings and restart them."""
    for unit, text in timer_dropins(db()).items():
        d = f"/etc/systemd/system/{unit}.timer.d"
        os.makedirs(d, exist_ok=True)
        with open(f"{d}/schedule.conf", "w") as f:
            f.write(text)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "restart"] + [u + ".timer" for u in TIMERS], check=True)
    print("timers updated")


def conn_test(name):
    """Root only (the keys are in root-only files): print {ok, detail} for one connection."""
    try:
        if name == "seerr":
            detail = "Seerr " + str(sapi(seerr_cfg(), "GET", "/status").get("version"))
        else:
            d = aapi(arr_cfg(), name.upper(), "GET", "/system/status")
            detail = f"{d.get('appName', name)} {d.get('version')}"
        print(json.dumps({"ok": True, "detail": detail}))
    except Exception as e:
        print(json.dumps({"ok": False, "detail": str(e)[:160]}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--deadline-hours", type=float, default=0)
    s.add_argument("--weekly", action="store_true", help="weekly run: time limit from settings, plus the rolling slice")
    s.add_argument("--root", action="append", help="test: walk only this path")
    sub.add_parser("requests")
    sub.add_parser("schedule-tick")
    sub.add_parser("replace")
    z = sub.add_parser("seerr")
    z.add_argument("--dry-run", action="store_true")
    r = sub.add_parser("report")
    r.add_argument("--no-send", action="store_true")
    r.add_argument("--if-enabled", action="store_true", help="timer run: skip when weekly emails are switched off")
    sub.add_parser("apply")
    sub.add_parser("refresh")
    sub.add_parser("housekeeping")
    sub.add_parser("backup")
    t = sub.add_parser("test")
    t.add_argument("name", choices=["sonarr", "radarr", "seerr"])
    a = ap.parse_args()
    JOBS = {"seerr": "seerr", "replace": "replace", "schedule-tick": "schedule", "scan": "scan", "report": "report", "refresh": "refresh", "housekeeping": "housekeeping", "backup": "backup"}
    with job(JOBS[a.cmd]) if a.cmd in JOBS else contextlib.nullcontext({}) as j:
        if a.cmd == "requests":
            requests()
        elif a.cmd == "schedule-tick":
            schedule_tick()
        elif a.cmd == "replace":
            replace_run()
        elif a.cmd == "seerr":
            seerr_sync(a.dry_run)
        elif a.cmd == "refresh":
            refresh_all(j)
        elif a.cmd == "housekeeping":
            housekeeping(j)
        elif a.cmd == "backup":
            backup_job(j)
        elif a.cmd == "scan":
            if a.root:
                ROOTS[:] = a.root
            scan(conf(db(), "deadline_h") if a.weekly else a.deadline_hours)
        elif a.cmd == "apply":
            apply_schedule()
        elif a.cmd == "test":
            conn_test(a.name)
        elif a.if_enabled and not conf(db(), "report_enabled"):
            j["detail"] = "skipped: weekly emails are switched off in Settings"
            print("weekly report is switched off in Settings")
        else:
            report(not a.no_send)
            j["detail"] = "emailed" if not a.no_send else "built, not sent"
