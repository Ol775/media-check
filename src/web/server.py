#!/usr/bin/env python3
"""media-check web: JSON API + static dashboard. Every request must carry a valid Cloudflare Access JWT for the owner."""
import collections, concurrent.futures, csv, hashlib, importlib.util, json, os, platform, re, signal, sqlite3, subprocess, sys, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request
from urllib.parse import parse_qs, urlparse

# the scanner owns the settings table, the library folders and the config paths; load it first so the two can never disagree
_sp = importlib.util.spec_from_file_location("mcscan", os.environ.get("MC_SCANNER") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "media-check.py"))
mc = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(mc)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth as authmod, runner

WEBKEYS = ("ACCESS_TEAM", "ACCESS_AUD", "AUTH_MODE", "OWNER_EMAIL", "PORT", "MC_DEV", "MC_AUTH", "MC_PASSWORD", "MC_USER", "MC_SECRET", "MC_PROXY_HEADER", "MC_TRUSTED_PROXIES", "MC_BIND")
CFG = {}
try:                                    # a VM keeps these in /opt/media-check/web.env; Docker and Homebrew set them as environment variables
    CFG = dict(l.strip().split("=", 1) for l in open(os.path.join(mc.CONF, "web.env")) if "=" in l and not l.startswith("#"))
except OSError:
    pass
CFG.update({k: os.environ[k] for k in WEBKEYS if os.environ.get(k)})
DEV = CFG.get("MC_DEV") == "1"          # local testing only: skips the sign-in check, binds 127.0.0.1
DB, REPORTS, STATIC = mc.DB, mc.REPORTS, os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
SCAN_UNITS = ("media-initial-scan", "media-scan", "media-scan-now")
TARGET_UNIT, REQ = "media-requests", mc.REQ
LABELS = {"media-initial-scan": "First full scan", "media-scan": "Weekly scan", "media-scan-now": "Scan of unread files", "media-requests": "Folder/drive scan"}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SCHEDULE_KEYS = ("scan_day", "scan_time", "report_day", "report_time")
CONNECTIONS = ("sonarr", "radarr", "seerr", "mailer")
R = runner.make(mc, lambda: settings_values())      # starts and stops jobs: systemd on a VM, the dashboard's own process runner elsewhere
AUTH = authmod.Auth({"MC_AUTH": "none"} if DEV else CFG, mc.STATE, quiet=DEV)


def configured(name):
    """Is this connection set up? A .env file or environment variables, whichever the install uses."""
    keys = {"sonarr": ("SONARR_URL", "SONARR_KEY"), "radarr": ("RADARR_URL", "RADARR_KEY"), "seerr": ("SEERR_URL", "SEERR_KEY"), "mailer": ("MAILER_URL", "SMTP_HOST")}[name]
    path = {"sonarr": mc.ARR_ENV, "radarr": mc.ARR_ENV, "seerr": mc.SEERR_ENV, "mailer": mc.ENV}[name]
    try:
        env = mc.read_env(path, mc.ARR_KEYS + mc.SEERR_KEYS + mc.MAIL_KEYS)
    except OSError:
        return False
    return (all(env.get(k) for k in keys) if name in ("sonarr", "radarr", "seerr") else any(env.get(k) for k in keys))
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png"}

if not DEV and AUTH.mode == "cloudflare":
    try:
        import jwt                      # pip install "PyJWT[crypto]"; only Cloudflare Access mode needs it
    except ImportError:
        raise SystemExit('MC_AUTH=cloudflare needs PyJWT: pip install "PyJWT[crypto]"')
    JWKS = jwt.PyJWKClient(f"https://{CFG['ACCESS_TEAM']}/cdn-cgi/access/certs", cache_keys=True, lifespan=3600)


def authorised(h):
    if DEV:
        return True
    if AUTH.mode != "cloudflare":
        u = AUTH.user(h)
        if u:
            h.user = u
        return bool(u)
    return cf_authorised(h)


def cf_authorised(h):
    tok = h.headers.get("Cf-Access-Jwt-Assertion", "")
    try:
        claims = jwt.decode(tok, JWKS.get_signing_key_from_jwt(tok).key, algorithms=["RS256"], audience=CFG["ACCESS_AUD"],
                            issuer=f"https://{CFG['ACCESS_TEAM']}", options={"require": ["exp", "iat", "aud", "iss"]})
        email = claims.get("email", "").lower()
        # AUTH_MODE=portal: the Access app's own policy (set in your sign-in provider) decides who may come in, and the audience
        # check above proves this token was issued for this app. Otherwise only the owner's email is accepted.
        if email and (CFG.get("AUTH_MODE") == "portal" or email == CFG["OWNER_EMAIL"].lower()):
            h.user = email
            return True
        sys.stderr.write("auth refused: token has no matching email\n")
    except Exception as e:
        sys.stderr.write("auth refused: %s\n" % type(e).__name__)
    return False


def q(sql, args=()):
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.create_function("drive", 1, mc.drive_of, deterministic=True)
    try:
        return [dict(r) for r in c.execute(sql, args)]
    finally:
        c.close()


def meta(k, d=None):
    r = q("SELECT v FROM meta WHERE k=?", (k,))
    return json.loads(r[0]["v"]) if r else d


def unit_active(u):
    return R.active(u)


def timer_next(u):
    return R.next_text(u)


def started(res):
    """A runner's (ok, error) as the (status, body) the API answers with."""
    return (200, {"ok": True}) if res[0] else (500, {"error": res[1]})


def setmeta(k, v):
    c = sqlite3.connect(DB, timeout=30)
    try:
        c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, json.dumps(v)))
        c.commit()
    finally:
        c.close()


def valid_root(p):
    p = os.path.normpath(str(p))
    if "\x00" in p or not mc.root_of(p) or not os.path.exists(p):
        raise ValueError("pick a folder on one of the media drives")
    return p


def roots():
    return {"roots": [{"path": r, "label": mc.label_of(r)} for r in mc.ROOTS], "auth": AUTH.mode, "runner": R.name}


def browse(p):
    if not p or p == "*":                    # the top: one entry per library folder
        return {"path": "*", "dirs": [mc.label_of(r) for r in mc.ROOTS if os.path.isdir(r)]}
    p = valid_root(p)
    ents = sorted(os.scandir(p), key=lambda e: e.name.lower()) if os.path.isdir(p) else []
    return {"path": p, "dirs": [e.name for e in ents if e.is_dir() and not e.name.startswith("$") and e.name not in ("System Volume Information", "Recovery")]}


def queue_len():
    return len([n for n in os.listdir(REQ) if n.endswith(".json")]) if os.path.isdir(REQ) else 0


def schedules():
    rows = q("SELECT id,path,force,days,at,enabled,created,last_run FROM schedules ORDER BY id")
    for r in rows:
        r["days"] = json.loads(r["days"])
    return rows


def path_info(p):
    """What a scan of this folder would cover, and roughly how long it takes at the recent read speed (80 MB/s if idle)."""
    root = valid_root(p)
    r = q("""SELECT COUNT(*) files, COALESCE(SUM(size),0) bytes, COALESCE(SUM(status='PENDING'),0) pending,
        COALESCE(SUM(status IN('ZERO','TINY','ERROR')),0) problems,
        COALESCE(SUM(CASE WHEN status='PENDING' THEN size ELSE 0 END),0) pending_bytes FROM files WHERE path=? OR substr(path,1,?)=?""", (root, len(root) + 1, root + "/"))[0]
    rate = q("SELECT COALESCE(SUM(size),0) b FROM files WHERE checked>? AND status!='PENDING' AND size>=1048576", (time.time() - 600,))[0]["b"] / 600
    r.update(path=root, rate_bps=max(rate, 8e7))
    return r


def reading_now():
    """Files an ffmpeg process is reading right now, with how far through each one is (from ffmpeg's -progress file)."""
    out = subprocess.run(["ps", "-eo", "args="], capture_output=True, text=True).stdout
    items = {}
    for line in out.splitlines():
        m = re.search(r"ffmpeg .*? -i (/.+?\.(?:mkv|mp4|avi|m4v|mov|ts|wmv|mpg|mpeg|webm|flv))(?: -|$)", line)
        if not m or not mc.root_of(m.group(1)):
            continue
        frac, pf = 0.0, re.search(r"-progress (\S+-(\d+)\.txt)", line)
        if pf:
            try:
                with open(pf.group(1), "rb") as f:
                    f.seek(0, 2); f.seek(max(0, f.tell() - 4096))
                    us = re.findall(rb"out_time_us=(\d+)", f.read())
                frac = min(1.0, int(us[-1]) / 1e6 / max(1, int(pf.group(2)))) if us else 0.0
            except OSError:
                pass
        items[m.group(1)] = frac
    sizes = {r["path"]: r["size"] for r in q("SELECT path,size FROM files WHERE path IN (%s)" % ",".join("?" * len(items)), tuple(items))} if items else {}
    return [{"path": p, "frac": f, "size": sizes.get(p, 0)} for p, f in sorted(items.items())]


def queue_items():
    out = []
    for n in sorted(os.listdir(REQ)) if os.path.isdir(REQ) else []:
        try:
            r = json.load(open(f"{REQ}/{n}"))
            out.append({"path": str(r["path"]), "force": bool(r.get("force")), "refresh": bool(r.get("refresh"))})
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return out


def scans():
    reading = reading_now()
    return {"reading": reading[:6], "inflight_bytes": sum(r["frac"] * r["size"] for r in reading), "targeted": meta("targeted"), "running": [u for u in SCAN_UNITS if unit_active(u)], "targeted_running": unit_active(TARGET_UNIT),
            "queued": queue_len(), "queue": queue_items(), "history": meta("scan_history", [])[-10:], "targeted_history": meta("targeted_history", [])[-10:]}


def settings_values():
    saved = meta("settings", {})
    return {k: saved.get(k, d) for k, d in mc.DEFAULTS.items()}


def system_info():
    out = {"db_bytes": os.path.getsize(DB) if os.path.exists(DB) else 0, "load": os.getloadavg(), "python": platform.python_version(),
           "scanner": os.path.getmtime(mc.__file__), "reports": len(os.listdir(REPORTS)) if os.path.isdir(REPORTS) else 0}
    for key, get in (("free_bytes", lambda: (lambda st: st.f_bavail * st.f_frsize)(os.statvfs(os.path.dirname(DB)))),
                     ("uptime_s", lambda: float(open("/proc/uptime").read().split()[0])),
                     ("ffmpeg", lambda: subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=5).stdout.split("\n")[0][:60])):
        try:
            out[key] = get()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return out


def links():
    st = settings_values()
    return {"jellyfin": st["jellyfin_url"], "seerr": st["seerr_url"] or (meta("seerr_status", {}) or {}).get("public_url", ""), "sonarr": st["sonarr_url"], "radarr": st["radarr_url"],
            "tv": meta("seerr_tv_tmdb", {}), "sn": meta("sonarr_slugs", {})}


def settings_info():
    return {"values": settings_values(), "defaults": mc.DEFAULTS, "limits": {k: [lo, hi] for k, (_, lo, hi) in mc.NUM.items()},
            "connections": {n: configured(n) for n in CONNECTIONS}, "system": system_info()}


def save_settings(body):
    try:
        new = mc.clean_settings(body.get("values"))
    except ValueError as e:
        return 400, {"error": str(e)}
    old, saved = settings_values(), meta("settings", {})
    saved.update(new)
    setmeta("settings", saved)
    if any(old[k] != new[k] for k in SCHEDULE_KEYS if k in new):
        ok, err = R.apply()
        if not ok:
            return 500, {"error": "Saved, but the timers couldn't be updated: " + err}
    return 200, {"ok": True, "values": settings_values()}


def test_connection(body):
    name = body.get("name")
    if name not in ("sonarr", "radarr", "seerr"):
        return 400, {"error": "unknown connection"}
    try:
        return 200, R.test(name)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return 200, {"ok": False, "detail": "the test couldn't run"}


def replacements():
    try:
        log = q("SELECT at,path,title,kind,how,blocklisted,result,state,detail,updated,new_path,retries FROM replacements ORDER BY id DESC LIMIT 60")
        used = q("SELECT COUNT(*) n FROM replacements WHERE how='auto' AND result='replaced' AND at>?", (time.time() - 86400,))[0]["n"]
    except sqlite3.OperationalError:       # the scanner creates the table on its first run
        log, used = [], 0
    return {"configured": configured("sonarr") or configured("radarr"), "auto": bool(meta("arr_auto", False)), "cap": settings_values()["arr_cap"], "min_age": settings_values()["arr_min_age_h"], "used": used,
            "run": meta("arr_run"), "preview": meta("arr_preview", []), "log": log}


def replace_request(body):
    path = str(body.get("path", ""))
    r = q("SELECT status FROM files WHERE path=?", (path,))
    if not r or r[0]["status"] not in ("ZERO", "TINY", "ERROR"):
        return 400, {"error": "that isn't a damaged file"}
    d = mc.ARR_DIR
    if not os.path.isdir(d):
        return 500, {"error": "replace queue missing"}
    with open(f"{d}/{int(time.time() * 1000)}-web.json", "w") as f:
        json.dump({"path": path}, f)
    return start_replace()


def start_replace():
    return started(R.start("media-replace.service"))


def seerr_info():
    st = meta("seerr_status")
    links = q("SELECT note,COUNT(*) n FROM seerr_links GROUP BY note")
    return {"configured": configured("seerr") or None, "status": st, "live": bool(meta("seerr_live", False)),
            "started": meta("seerr_started"), "comment": bool(meta("seerr_comment", True)), "auto_open": bool(meta("seerr_auto_open", True)), "resolve": bool(meta("seerr_resolve", True)),
            "preview": meta("seerr_preview", []), "next_sync": timer_next("media-seerr.timer"), "backlog": sum(r["n"] for r in links if r["note"] == "baseline"),
            "links": {r["note"]: r["n"] for r in links},
            "opened": q("SELECT path,issue_id,created,note FROM seerr_links WHERE issue_id>0 ORDER BY created DESC LIMIT 15"),
            "handled": q("SELECT issue_id,handled,result FROM seerr_seen ORDER BY handled DESC LIMIT 15")}


_tcache = {"t": 0, "v": None}


def title_key(p):
    """The title's own folder: everything up to the first {tmdb-N}/{tvdb-N} tag (Sonarr/Radarr naming), else the file's folder."""
    m = re.search(r"\{(?:tmdb|tvdb)-\d+\}", p)
    return p[:m.end()] if m else os.path.dirname(p)


def titles():
    now = time.time()
    if _tcache["v"] and now - _tcache["t"] < 15:
        return _tcache["v"]
    agg = {}
    for r in q("SELECT path,size,status FROM files"):
        k = title_key(r["path"])
        a = agg.get(k)
        if a is None:
            a = agg[k] = {"path": k, "files": 0, "bytes": 0, "ok": 0, "pending": 0, "problems": 0, "kind": "tv" if "{tvdb-" in k else "movie" if "{tmdb-" in k else "other"}
        a["files"] += 1
        a["bytes"] += r["size"] or 0
        if r["status"] == "OK": a["ok"] += 1
        elif r["status"] == "PENDING": a["pending"] += 1
        else: a["problems"] += 1
    out = sorted(agg.values(), key=lambda a: os.path.basename(a["path"]).lower())
    _tcache.update(t=now, v=out)
    return out


def title_files(path):
    path = valid_root(path)
    return q("SELECT path,size,status,duration,detail,checked,damage FROM files WHERE substr(path,1,?)=? ORDER BY path", (len(path) + 1, path + "/"))


def overview():
    now = time.time()
    drives = q("""SELECT drive(path) drive, COUNT(*) files, SUM(size) bytes,
        SUM(status='OK') ok, SUM(status IN('ZERO','TINY','ERROR')) problems, SUM(status='PENDING') pending,
        SUM(CASE WHEN status='PENDING' THEN size ELSE 0 END) pending_bytes FROM files GROUP BY drive ORDER BY drive""")
    tot = {k: sum(d[k] or 0 for d in drives) for k in ("files", "bytes", "ok", "problems", "pending", "pending_bytes")}
    rate = (q("SELECT COALESCE(SUM(size),0) b FROM files WHERE checked>? AND status!='PENDING' AND size>=1048576", (now - 600,))[0]["b"]) / 600
    running = [u for u in SCAN_UNITS if unit_active(u)]
    running_t = [TARGET_UNIT] if unit_active(TARGET_UNIT) else []
    return {"now": now, "totals": tot, "drives": drives, "running": running, "rate_bps": rate,
            "eta_s": tot["pending_bytes"] / rate if rate > 1e6 and running else None,
            "hourly": q("SELECT CAST(checked/3600 AS INT)*3600 t, SUM(size) b FROM files WHERE checked>? AND size>=1048576 GROUP BY t ORDER BY t", (now - 86400,)),
            "recent": q("SELECT path,status,size,checked FROM files WHERE checked IS NOT NULL ORDER BY checked DESC LIMIT 12"),
            "last_scan": meta("last_scan"), "history": meta("scan_history", [])[-8:],
            "next_scan": timer_next("media-scan.timer"), "next_report": timer_next("media-report.timer"),
            "bad_roots": meta("bad_roots", []),
            "running_labels": [LABELS[u] for u in running + running_t], "targeted": meta("targeted"), "targeted_running": unit_active(TARGET_UNIT),
            "queued": queue_len(),
            "arr": configured("sonarr") or configured("radarr"),
            "seerr": {"configured": configured("seerr"), "ok": (meta("seerr_status") or {}).get("ok"), "live": bool(meta("seerr_live", False))}}


def problems(qs):
    where, args = ["status IN('ZERO','TINY','ERROR')"], []
    if qs.get("status", [""])[0] in ("ZERO", "TINY", "ERROR"):
        where.append("status=?"); args.append(qs["status"][0])
    if re.fullmatch(r"[a-z0-9_-]{1,32}", qs.get("drive", [""])[0]):
        where.append("drive(path)=?"); args.append(qs["drive"][0])
    if qs.get("q", [""])[0]:
        where.append("path LIKE ? ESCAPE '\\'"); args.append("%" + re.sub(r"([%_\\])", r"\\\1", qs["q"][0][:100]) + "%")
    w = " AND ".join(where)
    off = max(int(qs.get("offset", ["0"])[0] or 0), 0)
    return {"total": q(f"SELECT COUNT(*) n FROM files WHERE {w}", args)[0]["n"],
            "rows": q(f"SELECT path,status,size,duration,first_seen,checked,detail,damage FROM files WHERE {w} ORDER BY status,path LIMIT 100 OFFSET ?", args + [off])}


def reports():
    os.makedirs(REPORTS, exist_ok=True)
    def rows(n):
        try:
            with open(f"{REPORTS}/{n}", newline="", encoding="utf-8") as f:
                return max(sum(1 for _ in csv.reader(f)) - 1, 0)
        except Exception:
            return None
    return sorted(({"name": n, "bytes": os.path.getsize(f"{REPORTS}/{n}"), "mtime": os.path.getmtime(f"{REPORTS}/{n}"), "rows": rows(n)}
                   for n in os.listdir(REPORTS) if n.endswith(".csv")), key=lambda r: -r["mtime"])


def start(unit):
    if any(unit_active(u) for u in SCAN_UNITS + ("media-report",)):
        return 409, {"error": "a scan or report is already running"}
    return started(R.start(unit))


def start_seerr():
    if unit_active("media-seerr"):
        return 409, {"error": "a sync is already running"}
    return started(R.start("media-seerr.service"))


def stop(which):
    """Stop what is running. A scan killed mid-file leaves that file PENDING, so nothing is lost or mislabelled."""
    targets = {"targeted": [TARGET_UNIT], "full": list(SCAN_UNITS), "all": [TARGET_UNIT, *SCAN_UNITS]}.get(which)
    if not targets:
        return 400, {"error": "unknown target"}
    stopped = []
    for u in targets:
        if u == TARGET_UNIT:
            for n in os.listdir(REQ) if os.path.isdir(REQ) else []:   # clear the queue first, or the next start would resume it
                try: os.unlink(f"{REQ}/{n}")
                except OSError: pass
        if unit_active(u):
            if R.stop(u)[0]:
                stopped.append(LABELS[u])
            if u == TARGET_UNIT:
                t = meta("targeted")
                if t and t.get("state") == "running":
                    setmeta("targeted", {**t, "state": "stopped", "end": time.time()})
    return 200, {"ok": True, "stopped": stopped}


def scan_path(body):
    root = valid_root(body.get("path", ""))
    os.makedirs(REQ, exist_ok=True)
    name = f"{int(time.time() * 1000)}-web.json"
    with open(f"{REQ}/{name}", "w") as f:
        json.dump({"path": root, "force": bool(body.get("force"))}, f)
    ok, err = R.start(f"{TARGET_UNIT}.service")
    return (200, {"ok": True, "path": root}) if ok else (500, {"error": err})


def refresh_list(body):
    """Queue a refresh of the file list (what exists where) for one drive/folder, or every mounted drive. Reads no files."""
    if body.get("all"):
        roots = [r for r in mc.ROOTS if os.path.isdir(r)]
        if not roots:
            return 404, {"error": "no drives are mounted"}
    else:
        roots = [valid_root(body.get("path", ""))]
    os.makedirs(REQ, exist_ok=True)
    with open(f"{REQ}/{int(time.time() * 1000)}-web.json", "w") as f:
        json.dump({"path": roots[0], "roots": roots, "refresh": True}, f)
    ok, err = R.start(f"{TARGET_UNIT}.service")
    return (200, {"ok": True, "roots": roots}) if ok else (500, {"error": err})


# ---------- Tasks page: every automatic job, its last/next run, run-now; and storage per drive ----------
BUSY = SCAN_UNITS + ("media-requests",)
# id, name, what it does, units that mean "running", timer, unit that Run now starts, fixed interval label (None: from Settings)
JOBS = [
    ("seerr", "Seerr sync", "Reads newly reported issues, scans the file each names and opens issues for newly found problems.", ("media-seerr",), "media-seerr.timer", "media-seerr.service", "Every minute"),
    ("replace", "Replacement tracker", "Follows each replacement through download, import and re-check. Replaces damaged files itself only if automatic replacement is on.", ("media-replace",), "media-replace.timer", "media-replace.service", "Every 10 minutes"),
    ("schedule", "Scheduled scans", "Starts any drive or folder scan whose scheduled time has come.", ("media-schedule",), "media-schedule.timer", "media-schedule.service", "Every 5 minutes"),
    ("refresh", "Refresh file list", "Looks at which files exist where on every drive. Reads no files, so it's quick. Skipped while a scan is running.", ("media-refresh",), "media-refresh.timer", "media-refresh.service", "Daily, 04:00"),
    ("scan", "Weekly scan", "Reads new and changed files, then a rolling part of the library so everything is re-read every few weeks.", SCAN_UNITS, "media-scan.timer", "media-scan-now.service", None),
    ("report", "Weekly report", "Emails the CSV of every problem found.", ("media-report", "media-report-weekly"), "media-report.timer", "media-report.service", None),
    ("backup", "Database backup", "Copies the scan database (results, settings, history) to the Backup page. Keeps the newest 20.", ("media-backup",), "media-backup.timer", "media-backup.service", "Daily, 03:30"),
    ("housekeeping", "Housekeeping", "Clears progress files a stopped scan left behind, trims events older than 90 days and compacts the database.", ("media-housekeeping",), "media-housekeeping.timer", "media-housekeeping.service", "Weekly, Sun 05:00"),
]


def timer_nexts():
    """{timer unit: next run as epoch seconds}."""
    return R.nexts()


def jobs():
    st, out, nexts = settings_values(), [], timer_nexts()
    for jid, name, desc, units, timer, _, every in JOBS:
        last = meta(f"job:{jid}")
        if not last and jid == "scan":                       # the weekly scan predates the recorder: use its own history until the next run
            h = (meta("scan_history", []) or [None])[-1]
            last = h and {"start": h.get("start"), "end": h.get("end"), "ok": True, "detail": f"{h.get('read', 0):,} files read"}
        running = any(unit_active(u) for u in units)
        out.append({"id": jid, "name": name, "desc": desc, "running": running, "next": None if running else nexts.get(timer), "last": last,
                    "every": every or f"Weekly, {st[jid + '_day'].capitalize()} {st[jid + '_time']}", "emails": jid == "report"})
    return {"jobs": out, "now": time.time()}


def run_job(body):
    j = next((x for x in JOBS if x[0] == body.get("id")), None)
    if not j:
        return 404, {"error": "unknown task"}
    if j[0] == "refresh" and any(unit_active(u) for u in BUSY):
        return 409, {"error": "a scan is running, so the file list refresh waits until it's done"}
    if any(unit_active(u) for u in j[3]):
        return 409, {"error": f"{j[1]} is already running"}
    if j[0] in ("scan", "report"):                          # same guard as the Run scan / Send report buttons
        return start(j[5])
    return started(R.start(j[5]))


_ST = {"t": 0, "v": None}


def storage():
    """Used / free / total per drive from the mounts themselves, and how much of it is video the scanner knows about. Cached 30 s: a stalled share must not pile up requests."""
    if _ST["v"] and time.time() - _ST["t"] < 30:
        return _ST["v"]
    seen = {r["d"]: r for r in q("SELECT drive(path) d, COUNT(*) n, COALESCE(SUM(size),0) b FROM files GROUP BY d")}
    floor = settings_values()["arr_min_free_gb"] * 1e9

    by_label = {mc.label_of(r): r for r in mc.ROOTS}

    def vfs(d):
        s = os.statvfs(by_label[d])
        return s.f_blocks * s.f_frsize, s.f_bavail * s.f_frsize, (s.f_blocks - s.f_bfree) * s.f_frsize

    ex = concurrent.futures.ThreadPoolExecutor(6)
    futs = {d: ex.submit(vfs, d) for d, r in by_label.items() if os.path.isdir(r)}
    concurrent.futures.wait(futs.values(), timeout=5)
    ex.shutdown(wait=False)
    drives = []
    for d, f in futs.items():
        t = f.result() if f.done() and not f.exception() else None
        row = {"drive": d, "files": seen.get(d, {}).get("n", 0), "video_bytes": seen.get(d, {}).get("b", 0), "ok": bool(t and t[0])}
        if row["ok"]:
            row.update(total=t[0], free=t[1], used=t[2], low=t[1] < floor or t[1] < t[0] * 0.02)
        drives.append(row)
    good = [d for d in drives if d["ok"]]
    out = {"drives": drives, "total": sum(d["total"] for d in good), "free": sum(d["free"] for d in good), "used": sum(d["used"] for d in good), "video_bytes": sum(d["video_bytes"] for d in good), "min_free": floor}
    _ST.update(t=time.time(), v=out)
    return out


# ---------- System pages: Health, About, Events, Backup, Updates ----------
START = time.time()
BUILD = hashlib.md5(open(mc.__file__, "rb").read() + open(__file__, "rb").read()).hexdigest()[:7]
WRITERS = BUSY + ("media-seerr", "media-replace", "media-refresh", "media-housekeeping", "media-backup", "media-schedule", "media-report")
MAX_AGE = {"seerr": 900, "replace": 3600, "schedule": 1800, "refresh": 3 * 86400, "backup": 3 * 86400, "housekeeping": 10 * 86400}      # a task that runs often and hasn't for this long has stopped
LEVEL_RANK = {"ok": 0, "info": 1, "warn": 2, "error": 3}
_APT = {"t": 0, "v": None}


def apt_info():
    """Pending system updates, read from apt's own cache (cached 10 min). Nothing is installed from here."""
    if _APT["v"] and time.time() - _APT["t"] < 600:
        return _APT["v"]
    out = {"updates": None, "security": None, "reboot": os.path.exists("/var/run/reboot-required"), "checked": None}
    try:
        r = subprocess.run(["/usr/lib/update-notifier/apt-check"], capture_output=True, text=True, timeout=30)
        n, sec = (r.stderr or r.stdout).strip().split(";")
        out.update(updates=int(n), security=int(sec))
        out["checked"] = os.path.getmtime("/var/lib/apt/periodic/update-success-stamp")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    _APT.update(t=time.time(), v=out)
    return out


HEALTH = {"v": None, "conn": {}, "conn_t": 0}


def health_checks():
    out = []
    add = lambda cid, level, title, detail="", link="": out.append({"id": cid, "level": level, "title": title, "detail": detail, "link": link})
    now = time.time()
    try:
        c = sqlite3.connect(DB, timeout=30)
        good = c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        c.close()
    except sqlite3.Error:
        good = False
    add("db", "ok" if good else "error", "Database", f"{os.path.getsize(DB) / 1e6:.1f} MB and passes its integrity check." if good else "The database failed its integrity check. Restore a backup.", "#/backup")
    bl = mc.backup_list()
    if not bl:
        add("backup", "warn", "No backups yet", "Press Back up now on the Backup page. A daily backup also runs at 03:30.", "#/backup")
    elif now - bl[0]["mtime"] > 3 * 86400:
        add("backup", "warn", "The last backup is old", f"The newest backup is {int((now - bl[0]['mtime']) / 86400)} days old. Check the Database backup task.", "#/tasks")
    else:
        add("backup", "ok", "Backups", f"{len(bl)} kept. The newest is from {time.strftime('%d %b %H:%M', time.localtime(bl[0]['mtime']))}.", "#/backup")
    st, flagged = storage(), 0
    for r in mc.ROOTS:
        if not os.path.isdir(r):
            add("root-" + mc.label_of(r), "error", f"Library folder '{mc.label_of(r)}' isn't there", f"{r} doesn't exist or can't be read. Check the mount (in Docker, the volume) and MC_ROOTS.", "#/storage"); flagged += 1
    for d in st["drives"]:
        name = d["drive"].upper() + ":"
        if not d["ok"]:
            add("drive-" + d["drive"], "error", f"{name} can't be read", "It didn't answer. Check that the drive or share is mounted and that this install can read it.", "#/storage"); flagged += 1
        elif d["free"] < 1e9:
            add("drive-" + d["drive"], "error", f"{name} has no free space", "Downloads onto it will fail until something is cleared or moved.", "#/storage"); flagged += 1
        elif d["low"]:
            add("drive-" + d["drive"], "warn", f"{name} is low on space", f"{d['free'] / 1e9:.0f} GB free. A replacement needs {st['min_free'] / 1e9:.0f} GB.", "#/storage"); flagged += 1
    if not flagged:
        add("drives", "ok", "Drives", f"All {len(st['drives'])} drives are readable with enough free space.", "#/storage")
    tot = q("SELECT SUM(status='PENDING') p, SUM(status IN('ZERO','TINY','ERROR')) b FROM files")[0]
    if tot["b"]:
        add("problems", "warn", f"{tot['b']} files need attention", "Empty, cut short or damaged files were found.", "#/problems")
    else:
        add("problems", "ok", "Files", "No damaged files are known.", "#/problems")
    hist = meta("scan_history", []) or []
    last_end = hist[-1]["end"] if hist else None
    if tot["p"]:
        add("unread", "info", f"{tot['p']:,} files haven't been read yet", "The weekly scan works through them. Start a scan on the Scans page to go faster.", "#/scans")
    if last_end and now - last_end > 10 * 86400 and not any(unit_active(u) for u in BUSY):
        add("scan-age", "warn", "No scan has finished lately", f"The last one finished {int((now - last_end) / 86400)} days ago.", "#/scans")
    nexts = timer_nexts()
    for jid, name, _, units, timer, _, _ in JOBS:
        last = meta(f"job:{jid}")
        if timer not in nexts and not any(unit_active(u) for u in units):
            add("timer-" + jid, "error", f"The {name} timer isn't scheduled", f"{timer} has no next run. Check it with systemctl.", "#/tasks")
        elif last and not last["ok"]:
            add("job-" + jid, "warn", f"{name} failed", f"{last.get('detail', '')[:160]} ({int((now - last['end']) / 3600)} h ago)", "#/tasks")
        elif last and jid in MAX_AGE and now - last["end"] > MAX_AGE[jid] and not any(unit_active(u) for u in units):
            add("stale-" + jid, "warn", f"{name} hasn't run lately", f"Last ran {int((now - last['end']) / 60)} minutes ago.", "#/tasks")
    off = [n.capitalize() for n in ("sonarr", "radarr", "seerr") if not configured(n)]
    if off:
        add("conn-off", "info", "Optional connections", f"{', '.join(off)} {'isn' if len(off) == 1 else 'aren'}'t set up. Media check works without them; Sonarr/Radarr add replacing damaged files and Seerr adds issue handling.", "#/settings")
    if AUTH.mode == "none" and not DEV:
        add("auth-none", "warn", "Sign-in is off", "Anyone who can reach this page can scan, delete and replace files. Set MC_AUTH=password (or proxy) unless this machine is private.", "#/about")
    for n, r in HEALTH["conn"].items():
        add("conn-" + n, "ok" if r.get("ok") else "error", n.capitalize(), r.get("detail", "") if r.get("ok") else f"Can't reach it: {r.get('detail', '')}", "#/settings")
    free = system_info().get("free_bytes")
    if free is not None and free < 1e9:
        add("vm-disk", "warn", "This machine is low on disk space", f"{free / 1e6:.0f} MB free where Media check keeps its data.", "#/about")
    apt = apt_info()
    if apt["reboot"]:
        add("reboot", "warn", "A restart is needed", "System updates were installed that need a restart to finish.", "#/updates")
    if apt["security"]:
        add("apt", "info", f"{apt['updates']} system updates are available", f"{apt['security']} are security updates.", "#/updates")
    if meta("arr_auto"):
        add("auto", "info", "Automatic replacement is on", "Damaged files are replaced through Sonarr and Radarr without asking.", "#/replace")
    out.sort(key=lambda x: -LEVEL_RANK[x["level"]])
    return out


def health_refresh(force_conn=False):
    now = time.time()
    if force_conn or now - HEALTH["conn_t"] > 300:
        with concurrent.futures.ThreadPoolExecutor(3) as ex:
            HEALTH["conn"] = dict(ex.map(lambda n: (n, test_connection({"name": n})[1]), [n for n in ("sonarr", "radarr", "seerr") if configured(n)]))      # one that isn't set up is optional, not an error
        HEALTH["conn_t"] = now
    checks = health_checks()
    HEALTH["v"] = {"checks": checks, "t": time.time(), "warn": sum(c["level"] == "warn" for c in checks), "error": sum(c["level"] == "error" for c in checks)}
    return HEALTH["v"]


def health_loop():
    while True:
        try:
            health_refresh()
        except Exception:
            traceback.print_exc()
        time.sleep(60)


def health():
    return HEALTH["v"] or health_refresh()


def about():
    sysi = system_info()
    try:
        os_name = next(l.split("=", 1)[1].strip().strip('"') for l in open("/etc/os-release") if l.startswith("PRETTY_NAME="))
    except (OSError, StopIteration):
        os_name = platform.system()
    lk = links()
    return {"version": mc.VERSION, "build": BUILD, "deployed": os.path.getmtime(mc.__file__), "started": START, "python": sysi["python"], "ffmpeg": sysi.get("ffmpeg", ""),
            "os": os_name, "kernel": platform.release(), "host": platform.node(), "tz": time.strftime("%Z"), "db": DB, "db_bytes": sysi["db_bytes"], "state": os.path.dirname(DB),
            "install": os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vm_uptime": sysi.get("uptime_s"), "free_bytes": sysi.get("free_bytes"), "backups": mc.BACKUPS,
            "links": [x for x in ({"name": "Jellyfin", "url": lk["jellyfin"]}, {"name": "Seerr", "url": lk["seerr"]}, {"name": "Sign-in portal", "url": os.environ.get("MC_PORTAL_URL", "")}) if x["url"]],
            "auth": AUTH.mode, "runner": R.name, "roots": [{"path": r, "label": mc.label_of(r)} for r in mc.ROOTS]}


_REL = {"t": 0, "v": None}
UPGRADE = {"docker": "docker compose pull && docker compose up -d   (in Portainer: Stacks > media-check > Pull and redeploy)", "brew": "brew upgrade media-check && brew services restart media-check"}


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def latest_release():
    """The newest GitHub release of this project, cached for 6 hours. Only when MC_UPDATE_CHECK=1 (the Docker image and Homebrew service set it):
    the original VM install never contacts GitHub. The request carries nothing about you or your library."""
    if os.environ.get("MC_UPDATE_CHECK") != "1":
        return {"enabled": False}
    if _REL["v"] and time.time() - _REL["t"] < 6 * 3600:
        return _REL["v"]
    repo = os.environ.get("MC_UPDATE_REPO", "Ol775/media-check")
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest", headers={"User-Agent": "media-check", "Accept": "application/vnd.github+json"})
        d = json.load(urllib.request.urlopen(req, timeout=8))
        tag = str(d["tag_name"]).lstrip("v")
        out = {"enabled": True, "latest": tag, "url": d.get("html_url", ""), "newer": vtuple(tag) > vtuple(mc.VERSION), "notes": str(d.get("body") or "")[:600]}
    except Exception as e:
        out = {"enabled": True, "error": f"couldn't check ({type(e).__name__})"}
    _REL.update(t=time.time(), v=out)
    return out


def updates():
    try:
        log = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "changelog.json")))
    except (OSError, ValueError):
        log = []
    return {"version": mc.VERSION, "build": BUILD, "deployed": os.path.getmtime(mc.__file__), "changelog": log, "system": apt_info(), "release": latest_release(),
            "install": os.environ.get("MC_INSTALL", ""), "upgrade": UPGRADE.get(os.environ.get("MC_INSTALL", ""), "")}


def events(qs):
    lvl, src, text = (qs.get(k, [""])[0] for k in ("lvl", "src", "q"))
    where, args = [], []
    if lvl == "warn":
        where.append("level IN('warn','error')")
    elif lvl in ("info", "error"):
        where.append("level=?"); args.append(lvl)
    if src:
        where.append("source=?"); args.append(src[:30])
    if text:
        where.append("(message LIKE ? OR who LIKE ?)"); args += [f"%{text[:80]}%"] * 2
    rows = q("SELECT ts,level,source,message,who FROM events" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT 300", args)
    return {"rows": rows, "sources": [r["source"] for r in q("SELECT DISTINCT source FROM events ORDER BY source")], "total": q("SELECT COUNT(*) n FROM events")[0]["n"]}


def backups():
    last = meta("job:backup")
    return {"backups": mc.backup_list(), "keep": mc.BACKUP_KEEP, "dir": mc.BACKUPS, "last": last, "next": timer_nexts().get("media-backup.timer"), "busy": [u for u in WRITERS if unit_active(u)]}


def backup_action(what, body):
    try:
        if what == "create":
            return 200, {"ok": True, "name": mc.backup_create("manual")}
        path = mc.backup_path(body.get("name"))
        if what == "delete":
            os.unlink(path)
            return 200, {"ok": True}
        busy = [u for u in WRITERS if unit_active(u)]
        if busy:
            return 409, {"error": "something is running right now (" + ", ".join(b.replace("media-", "") for b in busy) + "). Wait for it to finish or stop it, then restore."}
        safety = mc.backup_restore(body["name"])
        R.apply()                       # put the timers back in line with the restored schedule settings
        _ST["v"] = None
        return 200, {"ok": True, "safety": safety}
    except ValueError as e:
        return 404, {"error": str(e)}
    except (OSError, sqlite3.Error, RuntimeError) as e:
        return 500, {"error": f"{type(e).__name__}: {str(e)[:160]}"}


ACTIONS = {"/api/scan-now": "Started a scan of unread files", "/api/report-now": "Sent the report email", "/api/recheck": "Re-checked a file", "/api/scan-path": "Queued a scan",
           "/api/refresh-list": "Queued a file list refresh", "/api/jobs/run": "Ran a task", "/api/stop": "Stopped scans", "/api/schedules": "Added a scan schedule",
           "/api/schedule-toggle": "Paused or resumed a scan schedule", "/api/schedule-delete": "Deleted a scan schedule", "/api/seerr-live": "Switched the Seerr link",
           "/api/seerr-settings": "Changed a Seerr option", "/api/replace": "Replaced a damaged file", "/api/arr-settings": "Changed automatic replacement",
           "/api/replace-now": "Ran the replacement tracker", "/api/settings": "Saved settings", "/api/seerr-sync": "Ran the Seerr sync",
           "/api/seerr-backlog": "Opened Seerr issues for the backlog", "/api/backup-create": "Created a backup", "/api/backup-delete": "Deleted a backup", "/api/backup-restore": "Restored a backup"}


def log_action(path, who, code, why, body):
    """Every button press lands on the Events page with who pressed it. Never allowed to fail the request."""
    if path not in ACTIONS or code == 401:
        return
    bits = [str(body[k])[:80] for k in ("name", "id", "which", "path") if isinstance(body, dict) and body.get(k)]
    if isinstance(body, dict) and path == "/api/settings" and isinstance(body.get("values"), dict):
        bits = [", ".join(sorted(body["values"])[:6])]
    elif isinstance(body, dict) and "live" in body:
        bits = ["live" if body["live"] else "dry run"]
    elif isinstance(body, dict) and "auto" in body:
        bits = ["on" if body["auto"] else "off"]
    msg = ACTIONS[path] + (": " + " ".join(bits) if bits else "") + (f" (refused: {why})" if code >= 400 and why else "")
    try:
        c = sqlite3.connect(DB, timeout=10)
        c.execute("INSERT INTO events(ts,level,source,message,who) VALUES(?,?,?,?,?)", (time.time(), "info" if code < 400 else "warn", "dashboard", msg[:400], who))
        c.commit()
        c.close()
    except sqlite3.Error:
        pass


def schedule_add(body):
    root = valid_root(body.get("path", ""))
    days = sorted({int(d) for d in body.get("days", []) if str(d).isdigit() and 0 <= int(d) <= 6})
    at = str(body.get("at", ""))
    if not days or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        return 400, {"error": "choose at least one day and a time"}
    c = sqlite3.connect(DB, timeout=30)
    try:
        c.execute("INSERT INTO schedules(path,force,days,at,enabled,created) VALUES(?,?,?,?,1,?)", (root, int(bool(body.get("force", True))), json.dumps(days), at, time.time()))
        c.commit()
    finally:
        c.close()
    return 200, {"ok": True}


def schedule_edit(body, op):
    c = sqlite3.connect(DB, timeout=30)
    try:
        sid = int(body.get("id"))
        n = (c.execute("DELETE FROM schedules WHERE id=?", (sid,)) if op == "delete"
             else c.execute("UPDATE schedules SET enabled=? WHERE id=?", (int(bool(body.get("enabled"))), sid))).rowcount
        c.commit()
    finally:
        c.close()
    return (200, {"ok": True}) if n else (404, {"error": "no such schedule"})


def recheck(path):
    """Read one file again now. It used to only flip the file back to Unread for the next scheduled scan, and refused a file that was
    already Unread, which is exactly when someone wants it read."""
    if not q("SELECT 1 FROM files WHERE path=?", (path,)):
        return 404, {"error": "that file isn't in the scan database (it may have been moved or deleted)"}
    return scan_path({"path": path, "force": True})


# ---------- live system metrics: CPU, RAM and read speed, sampled every 5 s into an hour of history ----------
SAMPLE_EVERY, METRICS = 5, collections.deque(maxlen=720)


def parse_cpu(t):
    v = [int(x) for x in t.splitlines()[0].split()[1:9]]           # user nice system idle iowait irq softirq steal
    return {"busy": v[0] + v[1] + v[2] + v[5] + v[6] + v[7], "wait": v[4], "total": sum(v)}


def parse_mem(t):
    m = {k: int(v) * 1024 for k, v in re.findall(r"^(MemTotal|MemAvailable):\s+(\d+) kB", t, re.M)}
    return {"total": m["MemTotal"], "used": m["MemTotal"] - m["MemAvailable"]}


def parse_net(t):
    return sum(int(l.split(":", 1)[1].split()[0]) for l in t.splitlines()[2:] if ":" in l and l.split(":", 1)[0].strip() != "lo")   # received bytes, every interface but loopback


def parse_cifs(t):
    return {m.group(1).lower(): int(m.group(2)) for m in re.finditer(r"(?s)\d+\) \\\\[^\\\s]+\\(\w+)\s.*?Bytes read: (\d+)", t)}


def counters():
    rd = lambda p: open(p).read()
    try:
        cifs = parse_cifs(rd("/proc/fs/cifs/Stats"))             # only where the drives are SMB mounts; otherwise there are no per-drive speeds
    except OSError:
        cifs = {}
    return {"t": time.time(), "cpu": parse_cpu(rd("/proc/stat")), "mem": parse_mem(rd("/proc/meminfo")), "net": parse_net(rd("/proc/net/dev")), "cifs": cifs}


def rates(a, b):
    """One sample from two counter snapshots. Read speed is bytes received over the network (every drive is an SMB share), per drive from the share's own byte counter."""
    dt, dc = max(b["t"] - a["t"], 1e-3), max(b["cpu"]["total"] - a["cpu"]["total"], 1)
    return {"t": b["t"], "cpu": 100 * (b["cpu"]["busy"] - a["cpu"]["busy"]) / dc, "wait": 100 * (b["cpu"]["wait"] - a["cpu"]["wait"]) / dc,
            "mem_used": b["mem"]["used"], "mem_total": b["mem"]["total"], "net": max(0, b["net"] - a["net"]) / dt,
            "drives": {d: max(0, n - a["cifs"].get(d, n)) / dt for d, n in b["cifs"].items()}}           # a share that remounted resets its counter: that reads as 0, not a negative


def sampler():
    if not os.path.exists("/proc/stat"):
        return                                                   # not Linux: no CPU/memory/network figures to sample
    prev = None
    while True:
        try:
            cur = counters()
            if prev:
                METRICS.append(rates(prev, cur))
            prev = cur
        except Exception as e:
            print("metrics sample failed:", type(e).__name__, e, flush=True)
            prev = None
        time.sleep(SAMPLE_EVERY)


def metrics():
    h = list(METRICS)
    if not h:
        return {"now": None, "history": []}
    pct = lambda s: 100 * s["mem_used"] / s["mem_total"]
    hist = [{"t": g[-1]["t"], "cpu": sum(s["cpu"] for s in g) / len(g), "mem": sum(pct(s) for s in g) / len(g), "net": sum(s["net"] for s in g) / len(g)}
            for g in (h[i:i + 4] for i in range(0, len(h), 4))]           # 20 s points: averaged, so a spike inside one isn't lost
    return {"now": {**h[-1], "mem": pct(h[-1])}, "history": hist}


# ---------- logs: the journal of Media check's own services, read through one fixed sudo command (no group membership, no arguments the web user can vary) ----------
LOG_UNITS = {"media-web": "Dashboard", "media-requests": "Scans", "media-scan": "Scans", "media-scan-now": "Scans", "media-initial-scan": "Scans", "media-seerr": "Seerr",
             "media-replace": "Replace", "media-report": "Reports", "media-report-weekly": "Reports", "media-schedule": "Schedules", "media-apply": "Settings"}
LOG_WINDOW = 5000
LOG_CMD = ["sudo", "-n", "/usr/bin/journalctl"] + [a for u in LOG_UNITS for a in ("-u", u + ".service")] + ["-n", str(LOG_WINDOW), "-o", "json", "--no-pager"]   # must match /etc/sudoers.d/media-web-logs exactly
_log_cache = (0, [])


def journal():
    """The recent journal lines as dicts, newest last. Cached for 3 s so several open tabs don't each run journalctl."""
    global _log_cache
    if time.time() - _log_cache[0] < 3:
        return _log_cache[1]
    if os.environ.get("MC_LOG_FILE"):                         # development: a saved sample instead of journalctl
        raw = open(os.environ["MC_LOG_FILE"]).read()
    else:
        raw = R.journal_raw(LOG_CMD)
    out = []
    for line in raw.splitlines():
        try:
            d = json.loads(line)
            m = d.get("MESSAGE", "")
            m = bytes(m).decode("utf-8", "replace") if isinstance(m, list) else str(m)
            unit = d.get("_SYSTEMD_UNIT", "")
            if unit == "init.scope":                          # systemd talking about the unit: only failures are worth a line
                unit = d.get("UNIT", "")
                if not re.search(r"(?i)failed|timed out|killed", m):
                    continue
            src = LOG_UNITS.get(unit.removesuffix(".service"))
            if not src or not m.strip() or re.match(r"(GET|HEAD) |pam_unix\(sudo", m):          # old access lines (the page polled every few seconds) and sudo's session chatter would bury everything else
                continue
            bad = re.search(r"(?i)traceback|exception|\bfailed\b|failed with|timed out", m) or int(d.get("PRIORITY", 6)) <= 3
            warn = re.match(r"file (ERROR|ZERO|TINY):|replace skipped|auth refused", m) or re.search(r"-> [45]\d\d\b", m) or int(d.get("PRIORITY", 6)) <= 4
            out.append({"t": int(d["__REALTIME_TIMESTAMP"]) / 1e6, "src": src, "level": "error" if bad else "warn" if warn else "info", "msg": m.rstrip()[:600]})
        except (ValueError, KeyError, TypeError):
            continue
    out.sort(key=lambda x: x["t"])
    _log_cache = (time.time(), out)
    return out


def logs(qs):
    src, lvl, text = qs.get("src", [""])[0], qs.get("lvl", [""])[0], qs.get("q", [""])[0].lower()[:100]
    allv = journal()
    rows = [r for r in allv if (not src or r["src"] == src) and (lvl != "warn" or r["level"] != "info") and (not text or text in r["msg"].lower())]
    return {"rows": rows[-400:][::-1], "matched": len(rows), "window": len(allv), "oldest": allv[0]["t"] if allv else None, "sources": sorted(set(LOG_UNITS.values()))}


class H(BaseHTTPRequestHandler):
    server_version = "media-check"

    def send(self, code, body, ctype="application/json", extra=()):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        if self.command == "POST":
            why = body.get("error", "") if isinstance(body, dict) and code >= 400 else ""
            sys.stderr.write("action %s by %s -> %s %s\n" % (urlparse(self.path).path, getattr(self, "user", "?"), code, why))
            log_action(urlparse(self.path).path, getattr(self, "user", "?"), code, why, getattr(self, "reqbody", None))
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/healthz":
            return self.send(200, {"ok": True})
        if AUTH.mode == "password" and not DEV and u.path in authmod.PUBLIC and not (u.path == "/login" and AUTH.user(self)):
            return self.send(200, open(os.path.join(STATIC, authmod.PUBLIC[u.path]), "rb").read(), TYPES.get(os.path.splitext(u.path)[1] or ".html"))
        if not authorised(self):
            if AUTH.mode == "password" and not u.path.startswith("/api/"):
                return self.send(302, b"", "text/plain", (("Location", "/login"),))
            return self.send(401, {"error": "unauthorised", **({"login": "/login"} if AUTH.mode == "password" else {})})
        if u.path == "/login":
            return self.send(302, b"", "text/plain", (("Location", "/"),))
        qs = parse_qs(u.query)
        try:
            if u.path == "/api/roots": return self.send(200, roots())
            if u.path == "/api/overview": return self.send(200, overview())
            if u.path == "/api/problems": return self.send(200, problems(qs))
            if u.path == "/api/reports": return self.send(200, reports())
            if u.path == "/api/titles": return self.send(200, titles())
            if u.path == "/api/title": return self.send(200, title_files(qs.get("path", [""])[0]))
            if u.path == "/api/browse": return self.send(200, browse(qs.get("path", [""])[0]))
            if u.path == "/api/schedules": return self.send(200, schedules())
            if u.path == "/api/scans": return self.send(200, scans())
            if u.path == "/api/path-info": return self.send(200, path_info(qs.get("path", [""])[0]))
            if u.path == "/api/seerr": return self.send(200, seerr_info())
            if u.path == "/api/replacements": return self.send(200, replacements())
            if u.path == "/api/settings": return self.send(200, settings_info())
            if u.path == "/api/links": return self.send(200, links())
            if u.path == "/api/logs": return self.send(200, logs(qs))
            if u.path == "/api/metrics": return self.send(200, metrics())
            if u.path == "/api/jobs": return self.send(200, jobs())
            if u.path == "/api/health": return self.send(200, health())
            if u.path == "/api/about": return self.send(200, about())
            if u.path == "/api/updates": return self.send(200, updates())
            if u.path == "/api/events": return self.send(200, events(qs))
            if u.path == "/api/backups": return self.send(200, backups())
            if u.path == "/api/backup-download":
                try:
                    name = qs.get("name", [""])[0]
                    return self.send(200, open(mc.backup_path(name), "rb").read(), "application/octet-stream", (("Content-Disposition", f'attachment; filename="{name}"'),))
                except (ValueError, OSError):
                    return self.send(404, {"error": "backup not found"})
            if u.path == "/api/storage": return self.send(200, storage())
            m = re.fullmatch(r"/api/reports/(media-check-[\d-]+\.csv)", u.path)
            if m and os.path.exists(f"{REPORTS}/{m[1]}"):
                return self.send(200, open(f"{REPORTS}/{m[1]}", "rb").read(), "text/csv", [("Content-Disposition", f'attachment; filename="{m[1]}"')])
        except ValueError as e:
            return self.send(400, {"error": str(e)[:200]})
        except Exception as e:
            return self.send(500, {"error": str(e)[:200]})
        name = "index.html" if u.path == "/" else u.path.lstrip("/")
        f = os.path.join(STATIC, name)
        if re.fullmatch(r"[\w.-]+", name) and os.path.isfile(f):
            return self.send(200, open(f, "rb").read(), TYPES.get(os.path.splitext(f)[1], "application/octet-stream"))
        self.send(404, {"error": "not found"})

    def do_POST(self):
        p0 = urlparse(self.path).path
        origin = self.headers.get("Origin")           # CSRF: same-origin only, custom header forces a CORS preflight
        csrf_ok = self.headers.get("X-Requested-With") == "media-check" and not (origin and urlparse(origin).netloc != self.headers.get("Host"))
        if p0 == "/api/login" and AUTH.mode == "password":
            if not csrf_ok:
                return self.send(403, {"error": "bad origin"})
            try:
                given = (json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1024)) or b"{}")).get("password", "")
            except ValueError:
                given = ""
            ip = self.client_address[0]
            ok, wait = AUTH.check_password(ip, given)
            if wait:
                return self.send(429, {"error": f"Too many wrong passwords. Try again in {wait // 60 + 1} minutes."})
            if not ok:
                sys.stderr.write(f"auth refused: wrong password from {ip}\n")
                return self.send(401, {"error": "That password isn't right."})
            sys.stderr.write(f"sign-in: {AUTH.name} from {ip}\n")
            return self.send(200, {"ok": True}, extra=(("Set-Cookie", AUTH.session_cookie(self.headers.get("X-Forwarded-Proto") == "https")),))
        if p0 == "/api/logout" and AUTH.mode == "password" and csrf_ok:
            return self.send(200, {"ok": True}, extra=(("Set-Cookie", AUTH.clear_cookie()),))
        if not authorised(self):
            return self.send(401, {"error": "unauthorised", **({"login": "/login"} if AUTH.mode == "password" else {})})
        if not csrf_ok:
            return self.send(403, {"error": "bad origin"})
        try:
            body = self.reqbody = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 4096)) or b"{}")
            p = urlparse(self.path).path
            if p == "/api/scan-now": return self.send(*start("media-scan-now.service"))
            if p == "/api/report-now": return self.send(*start("media-report.service"))
            if p == "/api/recheck" and isinstance(body.get("path"), str): return self.send(*recheck(body["path"]))
            if p == "/api/scan-path": return self.send(*scan_path(body))
            if p == "/api/refresh-list": return self.send(*refresh_list(body))
            if p == "/api/jobs/run": return self.send(*run_job(body))
            if p == "/api/backup-create": return self.send(*backup_action("create", body))
            if p == "/api/backup-delete": return self.send(*backup_action("delete", body))
            if p == "/api/backup-restore": return self.send(*backup_action("restore", body))
            if p == "/api/health-refresh": return self.send(200, health_refresh(True))
            if p == "/api/stop": return self.send(*stop(body.get("which", "")))
            if p == "/api/schedules": return self.send(*schedule_add(body))
            if p == "/api/schedule-toggle": return self.send(*schedule_edit(body, "toggle"))
            if p == "/api/schedule-delete": return self.send(*schedule_edit(body, "delete"))
            if p == "/api/seerr-live": setmeta("seerr_live", bool(body.get("live"))); return self.send(200, {"ok": True})
            if p == "/api/seerr-settings" and {"comment", "auto_open", "resolve"} & body.keys():
                for k in ("comment", "auto_open", "resolve"):
                    if k in body: setmeta("seerr_" + k, bool(body[k]))
                return self.send(200, {"ok": True})
            if p == "/api/replace": return self.send(*replace_request(body))
            if p == "/api/arr-settings" and "auto" in body: setmeta("arr_auto", bool(body["auto"])); return self.send(200, {"ok": True})
            if p == "/api/replace-now": return self.send(*start_replace())
            if p == "/api/settings": return self.send(*save_settings(body))
            if p == "/api/test-connection": return self.send(*test_connection(body))
            if p == "/api/seerr-sync": return self.send(*start_seerr())
            if p == "/api/seerr-backlog": setmeta("seerr_backlog_open", True); return self.send(200, {"ok": True})
        except Exception as e:
            if not isinstance(e, ValueError):           # a bad request is the user's; anything else is a bug worth a traceback
                traceback.print_exc()
            return self.send(400, {"error": str(e)[:200]})
        self.send(404, {"error": "not found"})

    def log_message(self, fmt, *a):
        pass         # no access log: the page polls every few seconds and would fill the journal. Actions and refusals are logged in send() and authorised().


if __name__ == "__main__":
    mc.db().close()                                       # makes sure tables added by newer versions (events) exist before the first request
    R.tee_stderr()
    if not DEV:
        R.start_scheduler()                              # a demo (MC_DEV) shouldn't start real jobs
    for sig in (signal.SIGTERM, signal.SIGINT):           # take the scanner's child processes down with the dashboard
        signal.signal(sig, lambda *a: (R.shutdown(), os._exit(0)))
    threading.Thread(target=sampler, daemon=True).start()
    threading.Thread(target=health_loop, daemon=True).start()
    bind = CFG.get("MC_BIND") or ("127.0.0.1" if DEV else "0.0.0.0")
    sys.stderr.write(f"Media check {mc.VERSION} on {bind}:{CFG.get('PORT', 8080)} · sign-in: {AUTH.mode} · jobs: {R.name} · libraries: {', '.join(mc.label_of(r) + '=' + r for r in mc.ROOTS)}\n")
    ThreadingHTTPServer((bind, int(CFG.get("PORT", 8080))), H).serve_forever()
