import importlib.util, os
os.environ["MC_DEV"] = "1"
import types
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "web", "server.py")).read().replace("/opt/media-check/web.env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "web.env"))
s = types.ModuleType("srv"); s.__dict__["__file__"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "web", "server.py"); exec(compile(src, "server.py", "exec"), s.__dict__)
rd = lambda n: open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "m", f"{n}.txt")).read()
c1, c2 = rd("stat").splitlines()
a, b = s.parse_cpu(c1), s.parse_cpu(c2); assert b["total"] > a["total"] and 0 <= b["busy"] - a["busy"] <= b["total"] - a["total"], (a, b)
m = s.parse_mem(rd("meminfo")); assert m["total"] > 1.5e9 and 0 < m["used"] < m["total"], m
n = s.parse_net(rd("netdev")); assert n > 1e12, n                        # eth0 only: lo is skipped
d = s.parse_cifs(rd("cifs")); assert set(d) == set("dfghkp") and all(v >= 0 for v in d.values()) and d["p"] > 1e11, d
# rates: 10 s apart, 500 MB received, share k read 400 MB, share d's counter reset by a remount, 2 of 4 CPU ticks busy
A = {"t": 100.0, "cpu": {"busy": 100, "wait": 10, "total": 1000}, "mem": {"total": 2e9, "used": 1e9}, "net": 1_000_000_000, "cifs": {"k": 5_000_000_000, "d": 9_000_000_000}}
B = {"t": 110.0, "cpu": {"busy": 150, "wait": 20, "total": 1100}, "mem": {"total": 2e9, "used": 1.2e9}, "net": 1_500_000_000, "cifs": {"k": 5_400_000_000, "d": 100}}
r = s.rates(A, B); assert r["net"] == 5e7 and r["drives"]["k"] == 4e7 and r["drives"]["d"] == 0 and round(r["cpu"]) == 50 and round(r["wait"]) == 10, r
# history is averaged into 20 s points and now carries the memory percentage
s.METRICS.clear()
for i in range(10): s.METRICS.append({**r, "t": 100 + 5 * i, "cpu": 10.0 * i, "net": 1e6 * i, "mem_used": 1e9})
o = s.metrics(); assert len(o["history"]) == 3 and o["history"][0]["cpu"] == 15.0 and round(o["now"]["mem"]) == 50, o
s.METRICS.clear(); assert s.metrics() == {"now": None, "history": []}
print("metrics checks passed")
