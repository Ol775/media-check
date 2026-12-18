#!/usr/bin/env python3
"""End-to-end check of a running install (Docker, Homebrew or a VM): sign in, scan a library holding one good and one empty video, read the results.

    python3 scripts/smoke.py http://localhost:8080 PASSWORD tv        # 'tv' is the library label (MC_ROOTS=tv=/media/tv)

The library must hold exactly: <root>/Smoke Show (2020) {tvdb-1}/Season 01/Smoke Show - S01E01 - good.mkv (a real video)
and ...S01E02 - empty.mkv (zero bytes). scripts/smoke-library.sh makes them.
"""
import http.cookiejar, json, sys, time, urllib.error, urllib.request

base, password, label = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "tv"
jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(path, body=None):
    req = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(),
                                 {"X-Requested-With": "media-check", "Content-Type": "application/json"})
    try:
        with op.open(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{path}: HTTP {e.code} {e.read()[:200]!r}")


def wait(what, ok, secs=120):
    end = time.time() + secs
    while time.time() < end:
        v = ok()
        if v:
            return v
        time.sleep(1.5)
    raise SystemExit(f"timed out waiting for {what}")


assert call("/healthz")["ok"]
try:                                                     # password mode: not signed in yet
    urllib.request.urlopen(base + "/api/roots", timeout=10)
    print("(sign-in is off: MC_AUTH=none)")
except urllib.error.HTTPError as e:
    assert e.code == 401, e.code
    call("/api/login", {"password": password})
roots = call("/api/roots")
root = next(r["path"] for r in roots["roots"] if r["label"] == label)
print(f"signed in ({roots['auth']}), jobs run by {roots['runner']}, library {label} = {root}")
call("/api/refresh-list", {"all": True})
wait("the file list", lambda: call("/api/overview")["totals"]["files"] >= 2)
call("/api/scan-path", {"path": root, "force": True})
res = wait("the scan to finish", lambda: (lambda o: o if o["totals"]["pending"] == 0 and not o["targeted_running"] else None)(call("/api/overview")))
t = res["totals"]
assert t["files"] == 2 and t["ok"] == 1 and t["problems"] == 1, t
bad = call("/api/problems")["rows"]
assert len(bad) == 1 and bad[0]["status"] == "ZERO" and "empty" in bad[0]["path"], bad
assert [d["drive"] for d in res["drives"]] == [label], res["drives"]
tasks = call("/api/jobs")["jobs"]
assert len(tasks) == 8 and all(j["next"] or j["running"] for j in tasks), "every job has a next run"
print("smoke test passed: 1 good file verified, 1 empty file flagged, jobs scheduled")
