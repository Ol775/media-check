"""The embedded runner (Docker / Homebrew): start, stop, logs, request-folder watching and timer times, with a fake scanner."""
import datetime as dt, json, os, sys, tempfile, time, types
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src", "web"))
import runner

tmp = tempfile.mkdtemp()
fake = os.path.join(tmp, "fake.py")
open(fake, "w").write('import sys, time\nprint("hello from", sys.argv[1], flush=True)\nif sys.argv[1] == "scan": time.sleep(60)\nif sys.argv[1] == "replace": sys.exit(3)\n')
req = os.path.join(tmp, "requests"); os.makedirs(req)
SET = {"scan_day": "tue", "scan_time": "00:00", "report_day": "wed", "report_time": "12:00"}
R = runner.Embedded(fake, tmp, req, lambda: SET)

def wait(f, n=50):
    for _ in range(n):
        if f(): return True
        time.sleep(0.1)
    return False

# start / active / logs
assert R.start("media-seerr.service") == (True, "") and wait(lambda: not R.active("media-seerr"))
raw = [json.loads(l) for l in R.journal_raw(None).splitlines()]
assert any(r["MESSAGE"] == "hello from seerr" and r["_SYSTEMD_UNIT"] == "media-seerr.service" and r["PRIORITY"] == "6" for r in raw), raw
assert R.start("media-nope")[0] is False
# a failing job is logged as a failure the Logs page will flag
R.start("media-replace"); assert wait(lambda: not R.active("media-replace"))
assert any("Failed with result" in json.loads(l)["MESSAGE"] and json.loads(l)["PRIORITY"] == "3" for l in R.journal_raw(None).splitlines())
# a long job stops, and a second start while it runs is a no-op
R.start("media-scan-now"); assert R.active("media-scan-now") and R.start("media-scan-now") == (True, "")
pid = R.procs["media-scan-now"].pid
assert R.stop("media-scan-now")[0] and wait(lambda: not R.active("media-scan-now"))
try: os.kill(pid, 0); raise SystemExit("process still alive")
except ProcessLookupError: pass
# logs survive a restart
R2 = runner.Embedded(fake, tmp, req, lambda: SET); assert any(r["u"] == "media-seerr" for r in R2.logq)
# a dropped request file starts the request runner by itself
open(os.path.join(req, "1-web.json"), "w").write("{}")
R._tick(); assert R.active("media-requests") or "media-requests" in R.procs
# timers: clock times
mon = dt.datetime(2026, 12, 21, 12, 0).timestamp()          # a Monday noon
f = lambda t: dt.datetime.fromtimestamp(t).strftime("%a %H:%M")
assert f(runner.next_cal(mon, "tue", "00:00")) == "Tue 00:00" and f(runner.next_cal(mon, None, "03:30")) == "Tue 03:30" and f(runner.next_cal(mon, "mon", "12:00")) == "Mon 12:00", "same time today has passed: next week"
assert dt.datetime.fromtimestamp(runner.next_cal(mon, "mon", "12:00")).day == 28
n = R.nexts()
assert set(n) == set(runner.TIMERS) and all(v > time.time() for v in n.values())
assert f(n["media-scan.timer"]) .startswith("Tue 00:00") and f(n["media-report.timer"]).startswith("Wed 12:00")
# changing the schedule in Settings moves the next run straight away
SET.update(scan_day="sun", scan_time="05:30"); assert f(R.nexts()["media-scan.timer"]) == "Sun 05:30"
# a refresh waits while a scan runs
R.procs["media-requests"] = types.SimpleNamespace(poll=lambda: None, pid=0)
R.nxt["media-refresh.timer"] = time.time() - 1; before = R.procs.get("media-refresh"); R._tick()
assert R.procs.get("media-refresh") is before and R.nxt["media-refresh.timer"] > time.time(), "refresh skipped and rescheduled"
R.procs.pop("media-requests")
# a timer that fires starts its job
R.nxt["media-backup.timer"] = time.time() - 1; R._tick(); assert "media-backup" in R.procs and R.nxt["media-backup.timer"] > time.time()
R.shutdown()
print("embedded runner checks passed")
