import importlib.util, os, tempfile, time
tmp = tempfile.mkdtemp(); os.environ["MC_DB"] = tmp + "/s.db"
os.environ.update(MC_LINK_SEERR="https://seerr.example.com", MC_LINK_SONARR="https://sonarr.example.com", MC_LINK_RADARR="https://radarr.example.com")
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
c = mc.db()
# defaults come from MC_LINK_* (blank when unset); blank is allowed (hides the button); junk is refused
d = mc.DEFAULTS; assert d["seerr_url"] == "https://seerr.example.com" and d["sonarr_url"] == "https://sonarr.example.com" and d["radarr_url"] == "https://radarr.example.com" and d["jellyfin_url"] == ""
assert mc.clean_settings({"sonarr_url": " https://sonarr.example.com/ ", "radarr_url": ""}) == {"sonarr_url": "https://sonarr.example.com", "radarr_url": ""}
for bad in ("javascript:alert(1)", "http://192.168.0.10:8989 x", "https://a.b/c?d", "ftp://x.y", "https://u@evil.com"):
    for k in ("seerr_url", "sonarr_url", "radarr_url"):
        try: mc.clean_settings({k: bad}); raise SystemExit(f"accepted {k}={bad}")
        except ValueError as e: assert k in str(e)
# slug map: built from Sonarr's series list, refreshed at most hourly, a failure leaves the old map alone
calls = []
mc.aapi = lambda cfg, kind, method, path, body=None: (calls.append(path), [{"tvdbId": 412366, "titleSlug": "dexter-new-blood"}, {"tvdbId": 0, "titleSlug": "x"}, {"tvdbId": 5}])[1]
mc.arr_slugs(c, {}); assert mc.getmeta(c, "sonarr_slugs") == {"412366": "dexter-new-blood"} and calls == ["/series"]
mc.arr_slugs(c, {}); assert len(calls) == 1, "cached for an hour"
mc.setmeta(c, "sonarr_slugs_at", time.time() - 4000)
def boom(*a, **k): raise OSError("down")
mc.aapi = boom; mc.arr_slugs(c, {}); assert mc.getmeta(c, "sonarr_slugs") == {"412366": "dexter-new-blood"}, "failure keeps the old map"
print("link checks passed")
