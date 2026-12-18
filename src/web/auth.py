"""Who may use the dashboard.

MC_AUTH picks how:
  cloudflare  Cloudflare Access puts a signed token on every request (server.py checks it). The default when ACCESS_TEAM is set: how the original install works.
  password    A login page. MC_PASSWORD is the password (if it is unset, one is generated on first start and shown in the log); the session is a signed cookie.
  proxy       A reverse proxy you run (Authelia, Authentik, Tailscale serve, ...) has already signed the visitor in and names them in a header.
              MC_TRUSTED_PROXIES (addresses or networks) says which peers may set it, so nobody else can pretend.
  none        No sign-in at all. Only for a machine nobody else can reach.
"""
import hashlib, hmac, ipaddress, os, re, secrets, sys, time

MODES = ("cloudflare", "password", "proxy", "none")
SESSION_S = 12 * 3600
PUBLIC = {"/login": "login.html", "/login.js": "login.js", "/app.css": "app.css", "/theme.js": "theme.js", "/logo.svg": "logo.svg", "/logo.png": "logo.png"}


class Auth:
    def __init__(self, cfg, state, quiet=False):
        self.cfg, self.state = cfg, state
        self.mode = (cfg.get("MC_AUTH") or ("cloudflare" if cfg.get("ACCESS_TEAM") else "password")).strip().lower()
        if self.mode not in MODES:
            raise SystemExit(f"MC_AUTH must be one of {', '.join(MODES)} (got '{self.mode}')")
        self.fails = {}                                           # ip -> [times of recent wrong passwords]
        self.proxies = []
        if self.mode == "password":
            self.key = self._secret("session.key", cfg.get("MC_SECRET"))
            self.password = cfg.get("MC_PASSWORD") or self._generated_password()
            self.name = re.sub(r"[^\w.@-]", "", cfg.get("MC_USER") or "") or "admin"
        elif self.mode == "proxy":
            self.header = cfg.get("MC_PROXY_HEADER") or "Remote-User"
            for part in (cfg.get("MC_TRUSTED_PROXIES") or "").split(","):
                if part.strip():
                    self.proxies.append(ipaddress.ip_network(part.strip(), strict=False))
            if not self.proxies:
                raise SystemExit("MC_AUTH=proxy needs MC_TRUSTED_PROXIES (the address or network your reverse proxy connects from), "
                                 "or anyone could send the sign-in header themselves")
        elif self.mode == "none" and not quiet:
            sys.stderr.write("WARNING: MC_AUTH=none, so anyone who can reach this page can scan, delete and replace files. Keep it off the internet.\n")

    def _secret(self, name, given):
        if given:
            return hashlib.sha256(given.encode()).digest()
        path = os.path.join(self.state, name)
        try:
            return bytes.fromhex(open(path).read().strip())
        except (OSError, ValueError):
            key = secrets.token_bytes(32)
            os.makedirs(self.state, exist_ok=True)
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                f.write(key.hex())
            return key

    def _generated_password(self):
        path = os.path.join(self.state, "initial-password")
        try:
            return open(path).read().strip()
        except OSError:
            pw = secrets.token_urlsafe(12)
            os.makedirs(self.state, exist_ok=True)
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                f.write(pw)
            sys.stderr.write(f"MC_PASSWORD isn't set, so one was generated. Sign in as '{self.cfg.get('MC_USER') or 'admin'}' with: {pw}\n"
                             f"(it is also in {path}; set MC_PASSWORD to choose your own)\n")
            return pw

    # ---- password mode
    def _sign(self, user, exp):
        return hmac.new(self.key, f"{user}|{exp}".encode(), hashlib.sha256).hexdigest()

    def session_cookie(self, secure):
        exp = int(time.time()) + SESSION_S
        return f"mc_session={self.name}|{exp}|{self._sign(self.name, exp)}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_S}" + ("; Secure" if secure else "")

    @staticmethod
    def clear_cookie():
        return "mc_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"

    def check_password(self, ip, given):
        """-> (ok, retry_after_s). Five wrong passwords from one address in five minutes locks that address out for the rest of the window."""
        now = time.time()
        recent = [t for t in self.fails.get(ip, []) if now - t < 300]
        if len(recent) >= 5:
            return False, int(300 - (now - recent[0])) + 1
        ok = hmac.compare_digest(hashlib.sha256(str(given).encode()).digest(), hashlib.sha256(self.password.encode()).digest())
        if ok:
            self.fails.pop(ip, None)
        else:
            self.fails[ip] = recent + [now]
            time.sleep(0.5)                                       # slows a guesser without making a typo painful
        return ok, 0

    # ---- every request
    def user(self, h):
        """The signed-in name for password, proxy and none modes, or None."""
        if self.mode == "none":
            return "local"
        if self.mode == "proxy":
            try:
                ip = ipaddress.ip_address(h.client_address[0].removeprefix("::ffff:"))
            except ValueError:
                return None
            name = (h.headers.get(self.header) or "").split(",")[0].strip()[:120]
            if name and any(ip in n for n in self.proxies):
                return name
            if name:
                sys.stderr.write(f"auth refused: {self.header} came from {ip}, which isn't a trusted proxy\n")
            return None
        for part in (h.headers.get("Cookie") or "").split(";"):                # password
            k, _, v = part.strip().partition("=")
            if k == "mc_session":
                try:
                    user, exp, sig = v.split("|")
                    if int(exp) > time.time() and hmac.compare_digest(sig, self._sign(user, int(exp))):
                        return user
                except ValueError:
                    pass
        return None
