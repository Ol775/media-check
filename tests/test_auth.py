"""Sign-in: password login over real HTTP, proxy-header trust, and the refusals."""
import http.client, importlib.util, json, os, sys, tempfile, threading, time, types
HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp()
os.environ.update(MC_DB=tmp + "/s.db", MC_RUNNER="embedded", MC_AUTH="password", MC_PASSWORD="correct horse", MC_USER="sam bad|name")
sp = importlib.util.spec_from_file_location("srv", os.path.join(HERE, "..", "src", "web", "server.py")); srv = importlib.util.module_from_spec(sp); sp.loader.exec_module(srv)
from http.server import ThreadingHTTPServer
httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.H); threading.Thread(target=httpd.serve_forever, daemon=True).start()
port = httpd.server_address[1]
def call(method, path, body=None, cookie=None, extra=None):
    c = http.client.HTTPConnection("127.0.0.1", port); h = {"X-Requested-With": "media-check", "Content-Type": "application/json", **(extra or {})}
    if cookie: h["Cookie"] = cookie
    c.request(method, path, json.dumps(body) if body is not None else None, h); r = c.getresponse(); data = r.read()
    return r.status, dict(r.getheaders()), data
assert srv.AUTH.mode == "password" and srv.AUTH.name == "sambadname", "the user name is cleaned so it can't break the cookie"
# not signed in: pages go to the login page, the API says where to log in, only the login assets and healthz are open
s, h, _ = call("GET", "/"); assert s == 302 and h["Location"] == "/login"
s, h, b = call("GET", "/api/overview"); assert s == 401 and json.loads(b)["login"] == "/login"
for public in ("/login", "/login.js", "/app.css", "/theme.js", "/logo.svg", "/healthz"): assert call("GET", public)[0] == 200, public
assert call("GET", "/app.js")[0] == 302 and call("GET", "/api/roots")[0] == 401 and call("POST", "/api/scan-now", {})[0] == 401
# wrong password, then right
s, _, b = call("POST", "/api/login", {"password": "nope"}); assert s == 401 and b"isn't right" in b
s, h, _ = call("POST", "/api/login", {"password": "correct horse"}, extra={"X-Forwarded-Proto": "https"})
assert s == 200 and "HttpOnly" in h["Set-Cookie"] and "SameSite=Strict" in h["Set-Cookie"] and "Secure" in h["Set-Cookie"]
ck = h["Set-Cookie"].split(";")[0]
s, _, b = call("GET", "/api/roots", cookie=ck); assert s == 200 and json.loads(b)["auth"] == "password"
assert call("GET", "/login", cookie=ck)[0] == 302, "already signed in"
# a forged or expired cookie, and the login POST without the CSRF header
user, exp, sig = ck.split("=", 1)[1].split("|")
assert call("GET", "/api/roots", cookie=f"mc_session={user}|{exp}|{'0' * 64}")[0] == 401
assert call("GET", "/api/roots", cookie=f"mc_session={user}|{int(exp) - 99999}|{srv.AUTH._sign(user, int(exp) - 99999)}")[0] == 401
c = http.client.HTTPConnection("127.0.0.1", port); c.request("POST", "/api/login", json.dumps({"password": "correct horse"}), {"Content-Type": "application/json"}); assert c.getresponse().status == 403
# signed in, a POST still needs the CSRF header
c = http.client.HTTPConnection("127.0.0.1", port); c.request("POST", "/api/settings", "{}", {"Cookie": ck, "Content-Type": "application/json"}); assert c.getresponse().status == 403
# logout clears it
s, h, _ = call("POST", "/api/logout", {}, cookie=ck); assert s == 200 and "Max-Age=0" in h["Set-Cookie"]
# lock-out after five wrong passwords from one address
for _ in range(5): call("POST", "/api/login", {"password": "x"})
s, _, b = call("POST", "/api/login", {"password": "correct horse"}); assert s == 429, "locked out even with the right password"
# a generated password is shown once and kept
os.environ.pop("MC_PASSWORD"); sys.path.insert(0, os.path.join(HERE, "..", "src", "web")); import auth
state = tempfile.mkdtemp(); a = auth.Auth({"MC_AUTH": "password"}, state); b2 = auth.Auth({"MC_AUTH": "password"}, state)
assert a.password == b2.password and len(a.password) >= 12 and os.stat(os.path.join(state, "initial-password")).st_mode & 0o077 == 0 and os.stat(os.path.join(state, "session.key")).st_mode & 0o077 == 0
# proxy mode: the header counts only from a trusted address
H = lambda ip, **hd: types.SimpleNamespace(client_address=(ip, 1), headers=hd)
p = auth.Auth({"MC_AUTH": "proxy", "MC_TRUSTED_PROXIES": "172.18.0.0/16, 10.0.0.5", "MC_PROXY_HEADER": "X-User"}, state)
assert p.user(H("172.18.0.9", **{"X-User": "alex"})) == "alex" and p.user(H("10.0.0.5", **{"X-User": "a, b"})) == "a"
assert p.user(H("10.9.9.9", **{"X-User": "alex"})) is None and p.user(H("172.18.0.9")) is None and p.user(H("::ffff:172.18.0.9", **{"X-User": "h"})) == "h"
for bad in ({"MC_AUTH": "proxy"}, {"MC_AUTH": "magic"}):
    try: auth.Auth(bad, state); raise SystemExit("accepted " + str(bad))
    except SystemExit as e: assert "MC_" in str(e)
assert auth.Auth({"MC_AUTH": "none"}, state, quiet=True).user(H("1.2.3.4")) == "local"
assert auth.Auth({"ACCESS_TEAM": "x.cloudflareaccess.com"}, state).mode == "cloudflare", "a web.env with ACCESS_TEAM keeps the original behaviour"
print("sign-in checks passed")
