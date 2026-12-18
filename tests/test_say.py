import importlib.util, os, re
os.environ["MC_DB"] = "/tmp/say.db"
sp = importlib.util.spec_from_file_location("mc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "media-check.py")); mc = importlib.util.module_from_spec(sp); sp.loader.exec_module(mc)
TV = "/mnt/d/Plex/TV/Dexter Original Sin (2024) {tvdb-430780}/Season 01/Dexter Original Sin (2024) - S01E03 - x.mkv"
MV = "/mnt/k/Plex/Movies 4K/Avatar (2009) {tmdb-19995}/Avatar (2009) {tmdb-19995} - [DSNP].mkv"
msgs = [mc.say_fine([(MV, "OK", "", 1, 1)]), mc.say_fine([(TV, "OK", "", 1, 1), (TV, "OK", "", 1, 1)]),
        mc.say_problem([(TV, "ERROR", "File ended prematurely", 1, None)], 1), mc.say_problem([(MV, "ERROR", "[matroska,webm @ 0x61] Element at 0x18226f0c3", 1, None)], 1),
        mc.say_problem([(MV, "ERROR", "read timed out", 1, None)], 1), mc.say_problem([(TV, "ZERO", "0 bytes", 0, None)] * 7, 9), mc.say_missing(),
        mc.say_opened(TV, "TINY", "only 5 bytes", 3), mc.say_replace_asked(TV), mc.say_replaced(MV), mc.say_replaced_bad(MV)]
for m in msgs:                                    # nothing technical or internal ever reaches a person
    assert not re.search(r"/mnt/|\.mkv|\{tmdb|\{tvdb|matroska|0x[0-9a-f]{4}|ffmpeg|ERROR|bytes\b|Sonarr|Radarr|GB\b", m), m
assert "season 1, episode 3 of Dexter Original Sin (2024)" in msgs[2] and "Avatar (2009)" in msgs[3]
assert "cut short" in msgs[2] and "damaged" in msgs[3] and "doesn't necessarily" in msgs[4] and "and 2 more" in msgs[5] and "3 files" in msgs[7]
assert mc.plain_problem("ERROR", "File ended prematurely")[1] and not mc.plain_problem("ERROR", "read timed out")[1]
print("wording checks passed")
