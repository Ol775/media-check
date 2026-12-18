import importlib.util, json, os, tempfile, types
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
def bad(raw, frag):
    try: mc.clean_settings(raw); assert False, raw
    except ValueError as e: assert frag in str(e), (raw, e)
# validation
assert mc.clean_settings({"workers": "3", "scan_day": "fri", "scan_time": "03:30", "report_enabled": 0, "exclude": [" Downloads ", "", "Downloads", "TV/Old"]}) == \
    {"workers": 3, "scan_day": "fri", "scan_time": "03:30", "report_enabled": False, "exclude": ["Downloads", "TV/Old"]}
bad({"workers": 9}, "between 1 and 4"); bad({"workers": "x"}, "whole number"); bad({"scan_day": "someday"}, "pick a day")
bad({"report_time": "24:00"}, "time like"); bad({"report_time": "7:00"}, "time like"); bad({"nope": 1}, "unknown"); bad({"exclude": ["x" * 121]}, "120")
assert mc.clean_settings({"jellyfin_url": " https://jf.example.com:8920/base/ "}) == {"jellyfin_url": "https://jf.example.com:8920/base"} and mc.clean_settings({"jellyfin_url": ""}) == {"jellyfin_url": ""}
for u in ("ftp://x.com", "javascript:alert(1)", "https://user@evil.com", "https://a.com/x y", "https://a.com/?q=1", "jellyfin.local"): bad({"jellyfin_url": u}, "address like")
bad({"exclude": ["a\nb"]}, "120"); bad({"exclude": ["a"] * 51}, "at most 50"); bad([], "object")
assert all(DEFAULT == mc.DEFAULTS[k] for k, DEFAULT in mc.DEFAULTS.items()) and set(mc.NUM) <= set(mc.DEFAULTS)
assert all(lo <= mc.DEFAULTS[k] <= hi for k, (_, lo, hi) in mc.NUM.items()), "every default sits inside its own range"
# loading into the globals
c = mc.db(); assert (mc.WORKERS, mc.TINY, mc.RETRY, mc.EXCLUDE) == (2, 1 << 20, 30, ())
mc.setmeta(c, "settings", {"workers": 3, "tiny_mb": 5, "slice_weeks": 4, "retry_secs": 0, "exclude": ["Downloads"], "arr_cap": 7, "arr_min_free_gb": 50})
c.commit(); c = mc.db()
assert (mc.WORKERS, mc.TINY, mc.SLICE, mc.RETRY, mc.EXCLUDE, mc.ARR_CAP, mc.ARR_MIN_FREE) == (3, 5 << 20, .25, 0, ("downloads",), 7, 50e9)
# inventory honours the exclusions and the tiny threshold
root = tmp + "/mnt/d"; os.makedirs(root + "/TV/Show"); os.makedirs(root + "/Downloads/x")
def mk(p, mb):
    with open(p, "wb") as f: f.truncate(int(mb * (1 << 20)))
mk(root + "/TV/Show/a.mkv", 9); mk(root + "/TV/Show/b.mkv", 3); mk(root + "/Downloads/x/c.mkv", 9)
mc.inventory(c, [root])
got = dict(c.execute("SELECT substr(path,-5), status FROM files").fetchall())
assert got == {"a.mkv": "PENDING", "b.mkv": "TINY"}, got
# excluded later: its rows are forgotten on the next walk
mc.setmeta(c, "settings", {"exclude": ["Show"]}); c.commit(); c = mc.db(); mc.inventory(c, [root])
assert [os.path.basename(p) for (p,) in c.execute("SELECT path FROM files")] == ["c.mkv"]   # the excluded show is forgotten, the rest stays
# timers
mc.setmeta(c, "settings", {"scan_day": "sat", "scan_time": "04:15", "report_time": "09:00"}); c.commit()
d = mc.timer_dropins(mc.db())
assert d["media-scan"] == "[Timer]\nOnCalendar=\nOnCalendar=Sat *-*-* 04:15:00\n" and d["media-report"].endswith("Wed *-*-* 09:00:00\n"), d
# connection tests
import io, contextlib
def run(name):
    b = io.StringIO()
    with contextlib.redirect_stdout(b): mc.conn_test(name)
    return json.loads(b.getvalue())
mc.arr_cfg = lambda: {}; mc.seerr_cfg = lambda: {}
mc.aapi = lambda cfg, kind, m, p, b=None: {"appName": kind.title(), "version": "4.0"}; mc.sapi = lambda cfg, m, p, b=None: {"version": "3.5"}
assert run("sonarr") == {"ok": True, "detail": "Sonarr 4.0"} and run("seerr") == {"ok": True, "detail": "Seerr 3.5"}
def boom(*a, **k): raise OSError("connection refused")
mc.aapi = boom; r = run("radarr"); assert r["ok"] is False and "refused" in r["detail"]
print("settings checks passed")
