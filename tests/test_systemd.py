"""The VM install (systemd): the runner must issue exactly the commands the dashboard always has, and the journal command must match the sudoers rule."""
import importlib.util, json, os, re, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp()
os.environ.update(MC_DB=tmp + "/s.db", MC_RUNNER="systemd", MC_DEV="1", MC_STATE=tmp)
sp = importlib.util.spec_from_file_location("srv", os.path.join(HERE, "..", "src", "web", "server.py")); srv = importlib.util.module_from_spec(sp); sp.loader.exec_module(srv)
R = srv.R; assert R.name == "systemd" and srv.mc.SYSTEMD
calls = []
class P:
    def __init__(s, out="", rc=0): s.stdout, s.stderr, s.returncode = out, "boom" if rc else "", rc
def fake(cmd, **kw):
    calls.append(cmd)
    if cmd[:2] == ["systemctl", "is-active"]: return P("active\n")
    if cmd[:2] == ["systemctl", "list-timers"]: return P(json.dumps([{"unit": "media-scan.timer", "next": 5_000_000}, {"unit": "x.timer", "next": None}]))
    if "test" in cmd: return P('{"ok": true, "detail": "Sonarr 4"}\n')
    return P()
subprocess.run = fake
SC = R.scanner; SUDO = ["sudo", "-n", "/usr/bin/systemctl"]
assert R.active("media-requests") is True and calls[-1] == ["systemctl", "is-active", "media-requests"]
assert R.start("media-scan-now.service") == (True, "") and calls[-1] == SUDO + ["start", "--no-block", "media-scan-now.service"]
R.start("media-replace"); assert calls[-1] == SUDO + ["start", "--no-block", "media-replace.service"]
R.stop("media-requests"); assert calls[-1] == SUDO + ["stop", "media-requests.service"]
R.stop("media-scan.service"); assert calls[-1] == SUDO + ["stop", "media-scan.service"]
R.apply(); assert calls[-1] == SUDO + ["start", "--no-block", "media-apply.service"]
assert R.test("sonarr") == {"ok": True, "detail": "Sonarr 4"} and calls[-1] == ["sudo", "-n", "/usr/bin/python3", SC, "test", "sonarr"]
assert R.nexts() == {"media-scan.timer": 5.0} and calls[-1] == ["systemctl", "list-timers", "--all", "--output=json", "--no-pager"]
R.next_text("media-scan.timer"); assert calls[-1] == ["systemctl", "show", "-p", "NextElapseUSecRealtime", "--value", "media-scan.timer"]
# the scanner's own job starts (a request, a replacement check) go through plain systemctl
srv.mc.kick("media-requests"); assert calls[-1] == ["systemctl", "start", "--no-block", "media-requests.service"]
# the dashboard's answers to the browser are built from those calls
assert srv.start_replace() == (200, {"ok": True}) and srv.unit_active("media-seerr") and srv.timer_nexts() == {"media-scan.timer": 5.0}
# the journal command must be exactly what /etc/sudoers.d/media-web-logs allows
rule = open(os.path.join(HERE, "..", "deploy", "sudoers", "media-web-logs")).read().split("NOPASSWD:")[1].strip()
assert srv.LOG_CMD[:3] == ["sudo", "-n", "/usr/bin/journalctl"] and " ".join(srv.LOG_CMD[2:]) == rule, (" ".join(srv.LOG_CMD[2:]), rule)
# every sudo systemctl command the dashboard can issue is one the shipped sudoers files permit
allowed = set()
for f in os.listdir(os.path.join(HERE, "..", "deploy", "sudoers")):
    for m in re.findall(r"/usr/bin/systemctl (start --no-block|stop) ([\w.-]+)", open(os.path.join(HERE, "..", "deploy", "sudoers", f)).read()): allowed.add(m)
for j in srv.JOBS:
    unit = j[5] if j[5].endswith(".service") else j[5] + ".service"
    assert ("start --no-block", unit) in allowed or ("start --no-block", unit.removesuffix(".service")) in allowed, f"no sudoers rule to start {unit}"
print("systemd (VM) checks passed")
