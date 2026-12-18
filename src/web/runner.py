"""How the dashboard starts, stops and schedules the scanner's jobs.

Systemd   a VM. The calls are exactly the ones the dashboard has always made (systemctl, a few fixed sudo commands, journalctl).
Embedded  a container or Homebrew, where there is no systemd. The dashboard starts the scanner itself, runs the timers in a thread
          and keeps the jobs' output in a log file for the Logs page.

make() picks one: mc.SYSTEMD is true when /run/systemd/system exists (override with MC_RUNNER=systemd|embedded).
"""
import collections, datetime as dt, json, os, signal, subprocess, sys, threading, time

# unit -> scanner arguments (the same commands the systemd services run)
CMDS = {
    "media-seerr": ["seerr"], "media-replace": ["replace"], "media-schedule": ["schedule-tick"], "media-refresh": ["refresh"],
    "media-scan": ["scan", "--weekly"], "media-scan-now": ["scan"], "media-initial-scan": ["scan"],
    "media-report": ["report"], "media-report-weekly": ["report", "--if-enabled"], "media-backup": ["backup"],
    "media-housekeeping": ["housekeeping"], "media-requests": ["requests"],
}
# timer -> (kind, unit, ...). after: first run N s after start, then N s after the last run ended (OnUnitInactiveSec). every: on the clock, every N s.
# cal: day (or None = daily), "HH:MM". set: day and time come from Settings.
TIMERS = {
    "media-seerr.timer": ("after", "media-seerr", 120, 60),
    "media-replace.timer": ("after", "media-replace", 180, 600),
    "media-schedule.timer": ("every", "media-schedule", 300),
    "media-refresh.timer": ("cal", "media-refresh", None, "04:00"),
    "media-housekeeping.timer": ("cal", "media-housekeeping", "sun", "05:00"),
    "media-backup.timer": ("cal", "media-backup", None, "03:30"),
    "media-scan.timer": ("set", "media-scan", ("scan_day", "scan_time")),
    "media-report.timer": ("set", "media-report-weekly", ("report_day", "report_time")),
}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SCANS = ("media-initial-scan", "media-scan", "media-scan-now", "media-requests")     # a refresh waits while any of these runs


def unit(u):
    return u.removesuffix(".service").removesuffix(".timer")


def next_cal(now, day, hhmm):
    """The next time (epoch seconds, local clock) after `now` that is `hhmm` on `day` ('mon'..'sun', or None for every day)."""
    h, m = (int(x) for x in hhmm.split(":"))
    base = dt.datetime.fromtimestamp(now)
    for i in range(9):
        c = (base + dt.timedelta(days=i)).replace(hour=h, minute=m, second=0, microsecond=0)
        if c.timestamp() > now and (day is None or c.weekday() == DAYS.index(day)):
            return c.timestamp()
    raise ValueError(f"no such time: {day} {hhmm}")


class Systemd:
    name = "systemd"

    def __init__(self, scanner):
        self.scanner = scanner

    def active(self, u):
        return subprocess.run(["systemctl", "is-active", u], capture_output=True, text=True).stdout.strip() in ("active", "activating")

    def start(self, u):
        r = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", u if "." in u else u + ".service"], capture_output=True, text=True)
        return r.returncode == 0, r.stderr.strip()[:200]

    def stop(self, u):
        r = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "stop", f"{unit(u)}.service"], capture_output=True, text=True)
        return r.returncode == 0, r.stderr.strip()[:200]

    def next_text(self, timer):
        return subprocess.run(["systemctl", "show", "-p", "NextElapseUSecRealtime", "--value", timer], capture_output=True, text=True).stdout.strip()

    def nexts(self):
        """{timer unit: next run as epoch seconds}, from one systemctl call (it covers both calendar and after-the-last-run timers)."""
        try:
            r = subprocess.run(["systemctl", "list-timers", "--all", "--output=json", "--no-pager"], capture_output=True, text=True, timeout=10)
            return {t["unit"]: t["next"] / 1e6 for t in json.loads(r.stdout) if t.get("next")}
        except (ValueError, KeyError, subprocess.SubprocessError):
            return {}

    def apply(self):
        """Settings changed the schedule: a root-only unit rewrites the timers."""
        r = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", "media-apply.service"], capture_output=True, text=True)
        return r.returncode == 0, r.stderr.strip()[:150]

    def test(self, name):
        r = subprocess.run(["sudo", "-n", "/usr/bin/python3", self.scanner, "test", name], capture_output=True, text=True, timeout=25)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def journal_raw(self, cmd):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if r.returncode:
            raise RuntimeError("couldn't read the journal: " + r.stderr.strip()[:150])
        return r.stdout

    def tee_stderr(self):
        pass                                                     # journald already has the dashboard's stderr

    def start_scheduler(self):
        pass

    def shutdown(self):
        pass


class Embedded:
    name = "embedded"

    def __init__(self, scanner, state, req, settings):
        self.scanner, self.state, self.req, self.settings = scanner, state, req, settings
        self.procs, self.finished, self.nxt, self.key = {}, {}, {}, {}
        self.boot = time.time()
        self.lock = threading.Lock()
        self.logq = collections.deque(maxlen=5000)
        self.logfile = os.path.join(state, "media-check.log")
        try:                                                     # the tail of the last run, so the Logs page isn't empty after a restart
            with open(self.logfile) as f:
                for l in f.readlines()[-5000:]:
                    try:
                        self.logq.append(json.loads(l))
                    except ValueError:
                        pass
        except OSError:
            pass

    # ---- jobs
    def active(self, u):
        p = self.procs.get(unit(u))
        return bool(p and p.poll() is None)

    def start(self, u):
        u = unit(u)
        args = CMDS.get(u)
        if not args:
            return False, f"no such job: {u}"
        with self.lock:
            if self.active(u):
                return True, ""                                  # like systemctl start on a running oneshot: nothing to do
            p = subprocess.Popen([sys.executable, "-u", self.scanner, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                 start_new_session=True)         # its own process group, so a stop takes ffmpeg down with it
            self.procs[u] = p
        threading.Thread(target=self._pump, args=(u, p), daemon=True).start()
        return True, ""

    def _pump(self, u, p):
        for line in p.stdout:
            if line.strip():
                self.log(u, line.rstrip())
        p.wait()
        self.finished[u] = time.time()
        if p.returncode not in (0, -signal.SIGTERM, -signal.SIGKILL):
            self.log(u, f"{u}.service: Failed with result 'exit-code' (code {p.returncode}).", 3)

    def stop(self, u):
        p = self.procs.get(unit(u))
        if not (p and p.poll() is None):
            return True, ""
        try:
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(8)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        return True, ""

    def shutdown(self):
        for u in list(self.procs):
            self.stop(u)

    def test(self, name):
        r = subprocess.run([sys.executable, self.scanner, "test", name], capture_output=True, text=True, timeout=25)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def apply(self):
        return True, ""                                          # the scheduler reads Settings itself

    # ---- timers
    def _fresh(self, now):
        st = self.settings()
        for timer, spec in TIMERS.items():
            kind = spec[0]
            if kind == "after":
                done = self.finished.get(spec[1])
                self.nxt[timer] = None if self.active(spec[1]) else max(self.boot + spec[2], (done or 0) + spec[3])
            elif kind == "set":
                key = (st[spec[2][0]], st[spec[2][1]])
                if self.key.get(timer) != key or timer not in self.nxt:
                    self.key[timer] = key
                    self.nxt[timer] = next_cal(now, *key)
            elif timer not in self.nxt:
                self.nxt[timer] = (now // spec[2] + 1) * spec[2] if kind == "every" else next_cal(now, spec[2], spec[3])

    def nexts(self):
        self._fresh(time.time())
        return {t: v for t, v in self.nxt.items() if v}

    def next_text(self, timer):
        v = self.nexts().get(timer)
        return time.strftime("%a %Y-%m-%d %H:%M:%S %Z", time.localtime(v)) if v else ""

    def _tick(self):
        now = time.time()
        if os.path.isdir(self.req) and any(n.endswith(".json") for n in os.listdir(self.req)) and not self.active("media-requests"):
            self.start("media-requests")                         # someone queued a scan: the scanner drops a file, this is its start button
        self._fresh(now)
        for timer, spec in TIMERS.items():
            due = self.nxt.get(timer)
            if not due or now < due:
                continue
            if spec[1] == "media-refresh" and any(self.active(u) for u in SCANS):
                pass                                             # a refresh waits for tomorrow rather than fight a scan
            elif not self.active(spec[1]):
                self.start(spec[1])
            if spec[0] in ("cal", "set"):
                self.nxt[timer] = next_cal(now + 1, *(spec[2:4] if spec[0] == "cal" else (self.key[timer])))
            elif spec[0] == "every":
                self.nxt[timer] = (now // spec[2] + 1) * spec[2]

    def start_scheduler(self):
        def loop():
            time.sleep(2)
            while True:
                try:
                    self._tick()
                except Exception as e:                           # a bad setting must not stop the other jobs
                    self.log("media-web", f"scheduler error: {type(e).__name__}: {e}", 3)
                time.sleep(10)
        threading.Thread(target=loop, daemon=True).start()

    # ---- logs
    def log(self, u, msg, prio=6):
        rec = {"t": int(time.time() * 1e6), "u": u, "m": msg, "p": prio}
        self.logq.append(rec)
        try:
            if os.path.exists(self.logfile) and os.path.getsize(self.logfile) > 4_000_000:
                os.replace(self.logfile, self.logfile + ".1")
            with open(self.logfile, "a") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass

    def journal_raw(self, cmd):
        """The log in journald's JSON shape, so the Logs page parses it the same way on every install."""
        return "\n".join(json.dumps({"MESSAGE": r["m"], "_SYSTEMD_UNIT": r["u"] + ".service", "__REALTIME_TIMESTAMP": str(r["t"]), "PRIORITY": str(r["p"])}) for r in self.logq)

    def tee_stderr(self):
        real, me = sys.stderr, self

        class Tee:
            def write(self, s):
                real.write(s)
                for l in s.splitlines():
                    if l.strip():
                        me.log("media-web", l.rstrip())
                return len(s)

            def flush(self):
                real.flush()
        sys.stderr = Tee()


def make(mc, settings):
    scanner = os.path.abspath(mc.__file__)
    return Systemd(scanner) if mc.SYSTEMD else Embedded(scanner, mc.STATE, mc.REQ, settings)
