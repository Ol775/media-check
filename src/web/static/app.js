"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = new Intl.NumberFormat("en-GB");
const bytes = b => b >= 1e12 ? (b / 1e12).toFixed(2) + " TB" : b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : b >= 1e6 ? (b / 1e6).toFixed(0) + " MB" : b >= 1e3 ? (b / 1e3).toFixed(0) + " kB" : nf.format(b) + " B";
const dur = s => s == null ? "–" : s >= 86400 ? (s / 86400).toFixed(1) + " d" : s >= 3600 ? Math.floor(s / 3600) + "h " + Math.round(s % 3600 / 60) + "m" : Math.max(Math.round(s / 60), 1) + "m";
const clock = t => t ? new Date(t * 1000).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "–";
const ago = t => { if (!t) return "–"; const s = Date.now() / 1000 - t; return s < 90 ? Math.round(s) + "s ago" : s < 5400 ? Math.round(s / 60) + "m ago" : s < 129600 ? Math.round(s / 3600) + "h ago" : Math.round(s / 86400) + "d ago"; };
let ROOTS = [], AUTH = "";
const rootOf = p => ROOTS.filter(r => p === r.path || p.startsWith(r.path + "/")).sort((a, b) => b.path.length - a.path.length)[0];
const rootPath = label => (ROOTS.find(r => r.label === label) || {}).path || "";
const drive = p => (rootOf(p) ? rootOf(p).label : "?").toUpperCase();
const rel = p => { const r = rootOf(p); return r ? r.label + p.slice(r.path.length) : p.replace(/^\//, ""); };
const loadRoots = () => fetch("/api/roots").then(r => r.ok ? r.json() : Promise.reject()).then(j => { ROOTS = j.roots; AUTH = j.auth; }).catch(() => {});
const fileCell = p => { const parts = rel(p).split("/"), base = parts.pop(); return `<span class="path" title="${esc(rel(p))}"><span class="fn">${esc(base)}</span><span class="dir">${esc(parts.slice(-2).join(" / "))}</span></span>`; };
const bar = (pct, cls = "") => `<svg class="bar ${cls}" viewBox="0 0 100 6" preserveAspectRatio="none" role="img" aria-label="${Math.round(pct)}%"><rect class="t" width="100" height="6" rx="3"/><rect class="f" width="${Math.max(0, Math.min(100, pct))}" height="6" rx="3"/></svg>`;
const HINT = {
  ZERO: "An empty file, usually from an import onto a full disk. Delete it and let Sonarr or Radarr search again.",
  TINY: "Under 1 MB, so almost certainly cut short. Delete it and search again.",
  ERROR: "ffmpeg could not read the whole file, even after a retry. Likely damaged or incomplete. If several files on one drive fail, check the drive."
};
const LBL = { OK: "Verified", PENDING: "Unread", ZERO: "Empty", TINY: "Too small", ERROR: "Damaged" };
const CLS = { OK: "ok", PENDING: "info", ZERO: "bad", ERROR: "bad", TINY: "warn" };
const status = s => `<span class="badge ${CLS[s] || "mute"}">${esc(LBL[s] || s)}</span>`;
/* how bad a damaged file is: r.damage is the scanner's JSON ({n errors, first = seconds it plays clean until, dur, cut, sev}) */
const dmg = r => { try { return r && r.damage ? JSON.parse(r.damage) : null; } catch { return null; } };
const SEV = { minor: ["Minor", "warn"], partial: ["Partial", "warn"], severe: ["Severe", "bad"] };
const sevBadge = r => { const d = dmg(r), s = d && SEV[d.sev]; return s ? ` <span class="badge ${s[1]}" title="${esc(dmgLine(d))}">${s[0]}</span>` : ""; };
const clock2 = s => { s = Math.round(s); return (s >= 3600 ? Math.floor(s / 3600) + ":" + String(Math.floor(s % 3600 / 60)).padStart(2, "0") : Math.floor(s / 60)) + ":" + String(s % 60).padStart(2, "0"); };
const dmgLine = d => `${d.cut ? "Plays to" : "Clean to"} ${clock2(d.first)} of ${clock2(d.dur)} (${d.dur ? Math.round(Math.min(d.first / d.dur, 1) * 100) : 0}%)${d.cut ? ", then stops" : ""} · ${d.n} error${d.n === 1 ? "" : "s"}`;
const sbar = (ok, pending, bad, total) => { const w = v => total ? v / total * 100 : 0, o = w(ok), p = w(pending), b = w(bad); return `<svg class="sbar" viewBox="0 0 100 6" preserveAspectRatio="none" role="img" aria-label="${ok} verified, ${pending} unread, ${bad} problems"><rect class="o" x="0" width="${o}" height="6"/><rect class="p" x="${o}" width="${p}" height="6"/><rect class="b" x="${o + p}" width="${b}" height="6"/></svg>`; };
const tname = p => p.split("/").pop().replace(/\s*\{(?:tmdb|tvdb)-\d+\}/, "");

/* "Open in Jellyfin" / "Seerr" / "Sonarr" / "Radarr": Jellyfin by search (an item link needs an API key), the others straight to the title (Seerr and Sonarr via id maps the scanner keeps) */
let linksP;
const getLinks = () => linksP ??= api("/api/links").catch(() => ({ tv: {} }));
const searchName = p => { const m = p.match(/\{(?:tmdb|tvdb)-\d+\}/); return (m ? p.slice(0, m.index) : p.replace(/\/[^/]*$/, "")).split("/").pop().replace(/\s*\(\d{4}\)\s*$/, "").trim(); };
async function mediaButtons(path) {
  const L = await getLinks(), q = encodeURIComponent(searchName(path)), tm = path.match(/\{tmdb-(\d+)\}/), tv = path.match(/\{tvdb-(\d+)\}/);
  const a = (label, href) => `<a class="btn sm" href="${esc(href)}" target="_blank" rel="noopener noreferrer">${label} ↗</a>`;
  return (L.jellyfin ? a("Open in Jellyfin", `${L.jellyfin}/web/#/search?query=${q}`) : "") +
    (L.seerr ? a("Open in Seerr", L.seerr.replace(/\/$/, "") + (tm ? `/movie/${tm[1]}` : tv && L.tv?.[tv[1]] ? `/tv/${L.tv[tv[1]]}` : `/search?query=${q}`)) : "") +
    (L.radarr && tm ? a("Open in Radarr", `${L.radarr}/movie/${tm[1]}`) : "") +
    (L.sonarr && tv ? a("Open in Sonarr", `${L.sonarr}/series${L.sn?.[tv[1]] ? "/" + L.sn[tv[1]] : ""}`) : "");
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  const j = await r.json().catch(() => ({}));
  if (r.status === 401 && j.login) { location.href = j.login; return new Promise(() => {}); }       // password sign-in: the session ended
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const post = (path, body = {}) => api(path, { method: "POST", headers: { "X-Requested-With": "media-check", "Content-Type": "application/json" }, body: JSON.stringify(body) });

let toastT;
function toast(msg, bad) {
  const t = $("#toast");
  t.textContent = msg; t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toastT); toastT = setTimeout(() => t.className = "", 4000);
}

/* ---------- header actions: first click arms (3 s), second click fires ---------- */
function arm(btn, label, run) {
  const lab = btn.querySelector("span") || btn, text = lab.textContent;
  btn.addEventListener("click", async () => {
    if (!btn.dataset.armed) {
      btn.dataset.armed = "1"; lab.textContent = label;
      setTimeout(() => { delete btn.dataset.armed; lab.textContent = text; }, 3000);
      return;
    }
    delete btn.dataset.armed; lab.textContent = text; btn.disabled = true;
    try { await run(); } catch (e) { toast(e.message, true); }
    btn.disabled = false; refreshState();
  });
}
arm($("#scanNow"), "Confirm scan", async () => { await post("/api/scan-now"); toast("Scan started: reads new, changed and re-queued files"); });
arm($("#reportNow"), "Confirm send", async () => { await post("/api/report-now"); toast("Report is being emailed"); });

/* ---------- state chip ---------- */
let last = null, lastKey = "", drawnAt = 0, fails = 0, lastOk = 0, attn = null;
function paintState(o) {
  const run = o.running.length;
  for (const b of [$("#scanNow"), $("#reportNow")]) { b.disabled = run > 0; b.title = run ? "A scan is running" : ""; }
  document.title = (o.totals.problems ? "(" + o.totals.problems + ") " : "") + "Media check";
  $("#state").innerHTML = `<i class="dot ${run ? "run" : o.totals.problems ? "bad" : "ok"}"></i><span>${run ? "Scanning" : o.totals.problems ? o.totals.problems + " problems" : "All clear"}</span>`;
  $("#probCount").textContent = o.totals.problems || "";
  const busy = run || o.targeted_running, z = o.seerr || {};
  $("#dotScans").className = "ndot" + (busy ? " run" : ""); $("#dotScans").parentNode.title = "Scans (4)" + (busy ? ": running" : "");
  const sd = !z.configured ? "" : z.ok === false ? "bad" : z.live ? "ok" : "warn";
  $("#dotSeerr").className = "ndot " + sd; $("#dotSeerr").parentNode.title = "Seerr (7)" + (!z.configured ? "" : z.ok === false ? ": not connecting" : z.live ? ": live" : ": dry run");
  const t = o.totals;
  $("#navprog").innerHTML = sbar(t.ok, t.pending, t.problems, t.files) + `<span>${checkedPct(t.files, t.pending)} checked</span>`;
}
/* ---------- sidebar: collapse, shortcuts ---------- */
const ROUTES = ["overview", "library", "problems", "scans", "reports", "replace", "seerr", "settings", "logs", "tasks", "storage", "health", "events", "backup", "updates"];      // keys 1-9, 0 for the tenth; Storage has none
document.querySelectorAll(".tabs a").forEach(a => { const i = ROUTES.indexOf(a.dataset.tab); a.title = a.querySelector("span").textContent + (i >= 0 && i < 10 ? " (" + (i + 1) % 10 + ")" : ""); });
function navMode(c) { document.body.classList.toggle("collapsed", c); $("#navToggle").setAttribute("aria-expanded", String(!c)); $("#navToggle").setAttribute("aria-label", c ? "Expand sidebar" : "Collapse sidebar"); try { localStorage.mcNav = c ? "1" : ""; } catch {} }
try { navMode(localStorage.mcNav === "1"); } catch {}
$("#navToggle").onclick = () => navMode(!document.body.classList.contains("collapsed"));
document.addEventListener("keydown", e => { if (e.metaKey || e.ctrlKey || e.altKey || /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return; const i = e.key === "0" ? 9 : +e.key - 1; if (ROUTES[i]) location.hash = "#/" + ROUTES[i]; });
async function refreshState() {
  try {
    const o = await api("/api/overview");
    fails = 0; lastOk = Date.now(); $("#banner").hidden = true;
    const key = JSON.stringify({ ...o, now: 0, rate_bps: Math.round(o.rate_bps / 1e6), eta_s: o.eta_s && Math.round(o.eta_s / 60) });
    const changed = key !== lastKey || Date.now() - drawnAt > 30000;
    last = o; lastKey = key; paintState(o);
    if (view === "scans" && changed && !document.activeElement.closest?.("#view input,#view select")) drawScans().catch(() => {});
    if (view === "overview" && changed) { if (!attn || o.totals.problems !== attn.total) attn = await api("/api/problems"); drawOverview(o); drawnAt = Date.now(); }
  } catch (e) {
    if (++fails >= 2) $("#banner").hidden = false; else toast(e.message, true);
  }
  $("#updated").textContent = lastOk ? "Updated " + ago(lastOk / 1000) : "–";
}

/* ---------- overview ---------- */
/* ---------- trend graph: smooth monotone curve, real axes, hover read-out ---------- */
const ab = v => v >= 1e12 ? +(v / 1e12).toFixed(1) + " TB" : v >= 1e9 ? +(v / 1e9).toFixed(0) + " GB" : +(v / 1e6).toFixed(0) + " MB";
const nice = v => { const p = 10 ** Math.floor(Math.log10(v)), n = v / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p; };
function curve(xs, ys) {                 // monotone cubic: smooth, but never overshoots a quiet hour into a false peak
  const n = xs.length, dx = [], sl = [];
  for (let i = 0; i < n - 1; i++) { dx[i] = xs[i + 1] - xs[i]; sl[i] = (ys[i + 1] - ys[i]) / dx[i]; }
  const t = [sl[0]]; for (let i = 1; i < n - 1; i++) t[i] = sl[i - 1] * sl[i] <= 0 ? 0 : (sl[i - 1] + sl[i]) / 2; t[n - 1] = sl[n - 2];
  for (let i = 0; i < n - 1; i++) { if (sl[i] === 0) { t[i] = t[i + 1] = 0; continue; } const a = t[i] / sl[i], b = t[i + 1] / sl[i], q = a * a + b * b; if (q > 9) { const k = 3 / Math.sqrt(q); t[i] = k * a * sl[i]; t[i + 1] = k * b * sl[i]; } }
  let d = `M${xs[0].toFixed(1)} ${ys[0].toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) d += `C${(xs[i] + dx[i] / 3).toFixed(1)} ${(ys[i] + t[i] * dx[i] / 3).toFixed(1)} ${(xs[i + 1] - dx[i] / 3).toFixed(1)} ${(ys[i + 1] - t[i + 1] * dx[i] / 3).toFixed(1)} ${xs[i + 1].toFixed(1)} ${ys[i + 1].toFixed(1)}`;
  return d;
}
function drawTrend(o) {
  const el = $("#trend"); if (!el) return;
  const w = Math.max(el.clientWidth, 280), h = 150, L = 58, R = 12, T = 10, B = 24, N = 24;
  const base = Math.floor(o.now / 3600) * 3600, m = new Map(o.hourly.map(r => [r.t, r.b]));
  const pts = Array.from({ length: N }, (_, i) => { const t = base - (N - 1 - i) * 3600; return { t, v: m.get(t) || 0 }; });
  const max = nice(Math.max(...pts.map(p => p.v), 1e8)), step = (w - L - R) / (N - 1);
  const xs = pts.map((_, i) => L + i * step), y = v => T + (h - T - B) * (1 - v / max), ys = pts.map(p => y(p.v));
  const line = curve(xs, ys), hr = t => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const grid = [0, .5, 1].map(f => `<line class="gl" x1="${L}" x2="${w - R}" y1="${y(max * f).toFixed(1)}" y2="${y(max * f).toFixed(1)}"/><text class="ax" x="${L - 8}" y="${(y(max * f) + 4).toFixed(1)}" text-anchor="end">${f ? ab(max * f) : "0"}</text>`).join("");
  const ticks = [0, 6, 12, 18, 23].map(i => `<text class="ax" x="${xs[i].toFixed(1)}" y="${h - 6}" text-anchor="${i === 0 ? "start" : i === 23 ? "end" : "middle"}">${i === 23 ? "now" : hr(pts[i].t)}</text>`).join("");
  const lastP = pts[N - 1];
  el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="Data read per hour over the last 24 hours. Latest hour: ${bytes(lastP.v)}">
    <defs><linearGradient id="tg" x1="0" y1="0" x2="0" y2="1"><stop class="g0" offset="0"/><stop class="g1" offset="1"/></linearGradient></defs>
    ${grid}${ticks}<path class="ar" d="${line}L${xs[N - 1].toFixed(1)} ${y(0)}L${L} ${y(0)}Z"/><path class="ln" d="${line}"/>
    <circle class="mk" cx="${xs[N - 1].toFixed(1)}" cy="${ys[N - 1].toFixed(1)}" r="3.5"/>
    <g class="tip" id="tip"><line class="tl" y1="${T}" y2="${h - B}"/><circle class="tc" r="4"/><text class="tt"></text></g>
    <rect class="hit" x="${L}" y="${T}" width="${w - L - R}" height="${h - T - B}"/></svg>`;
  const svg = el.firstChild, tip = $("#tip", svg), tl = $(".tl", tip), tc = $(".tc", tip), tt = $(".tt", tip);
  const at = e => { const i = Math.max(0, Math.min(N - 1, Math.round((e.clientX - svg.getBoundingClientRect().left - L) / step))), p = pts[i];
    tl.setAttribute("x1", xs[i]); tl.setAttribute("x2", xs[i]); tc.setAttribute("cx", xs[i]); tc.setAttribute("cy", ys[i]);
    tt.textContent = `${bytes(p.v)} · ${i === N - 1 ? "this hour" : hr(p.t)}`; tt.setAttribute("x", xs[i] + (xs[i] > w * .65 ? -10 : 10)); tt.setAttribute("y", Math.max(ys[i] - 10, T + 10)); tt.setAttribute("text-anchor", xs[i] > w * .65 ? "end" : "start"); tip.classList.add("on"); };
  const hit = $(".hit", svg); hit.addEventListener("pointermove", at); hit.addEventListener("pointerdown", at); hit.addEventListener("pointerleave", () => tip.classList.remove("on"));
}
let rzT; addEventListener("resize", () => { clearTimeout(rzT); rzT = setTimeout(() => { if (view === "overview" && last) drawTrend(last); }, 150); });
/* ring gauge: green = verified, red = problems, the grey track = not read yet */
function ring(ok, bad, total, size, big, small) {
  const sw = Math.round(size * .1), r = (size - sw) / 2, c = 2 * Math.PI * r, m = size / 2;
  const f = total ? ok / total : 0, b = total ? Math.max(bad / total, bad ? 3 / c : 0) : 0;
  const arc = (cls, from, len) => len > 0 ? `<circle class="${cls}" cx="${m}" cy="${m}" r="${r}" stroke-width="${sw}" stroke-dasharray="${(len * c).toFixed(2)} ${c.toFixed(2)}" stroke-dashoffset="${(-from * c).toFixed(2)}" transform="rotate(-90 ${m} ${m})"/>` : "";
  return `<svg class="ring" viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" role="img" aria-label="${esc(big)} ${esc(small)}"><circle class="rt" cx="${m}" cy="${m}" r="${r}" stroke-width="${sw}"/>${arc("ro", 0, f)}${arc("rb", f, b)}<text class="rbig" x="${m}" y="${m - size * .03}" dy=".35em" text-anchor="middle" font-size="${(size * .22).toFixed(1)}">${esc(big)}</text><text class="rsm" x="${m}" y="${m + size * .17}" text-anchor="middle" font-size="${Math.max(9, size * .09).toFixed(1)}">${esc(small)}</text></svg>`;
}
const checkedPct = (files, pending) => files ? Math.floor((files - pending) / files * 100) + "%" : "–";

function drawOverview(o) {
  if ($("#view").dataset.v !== "overview") return;
  const t = o.totals, done = t.bytes ? (1 - t.pending_bytes / t.bytes) * 100 : 100;
  OV = o; const ls = o.last_scan, run = o.running.length;
  const say = t.problems ? [`${nf.format(t.problems)} ${t.problems === 1 ? "file needs" : "files need"} attention.`, "bad"] : t.pending ? ["No problems found so far.", ""] : ["Every file checked is fine.", "ok"];
  const rows = (attn?.rows || []).slice(0, 8);
  $("#view").innerHTML = `
  <div class="grid kpis">
    <div class="card kpi"><span>Library</span><b>${nf.format(t.files)}</b><small>files · ${bytes(t.bytes)}</small></div>
    <div class="card kpi ok"><span>Verified OK</span><b>${nf.format(t.ok)}</b><small>${t.files ? (t.ok / t.files * 100).toFixed(1) : 0}% of files</small></div>
    <div class="card kpi ${t.problems ? "bad" : ""}"><span>Problems</span><b>${nf.format(t.problems)}</b><small><a href="#/problems">${t.problems ? "view list" : "none found"}</a></small></div>
    <div class="card kpi"><span>Not yet read</span><b>${nf.format(t.pending)}</b><small>${bytes(t.pending_bytes)} remaining</small></div>
    <div class="card kpi"><span>Read speed</span><b id="rdBig">…</b><small id="rdSub"></small></div>
  </div>
  <div class="card" id="sysCard"></div>
  <div class="card" id="stoCard"></div>
  <div class="grid two">
    <div class="card"><div class="ringrow">${ring(t.ok, t.problems, t.files, 132, checkedPct(t.files, t.pending), "checked")}
      <div class="rinfo"><p class="say ${say[1]}">${say[0]}</p>
      <p class="legend"><span><i class="lo"></i>Verified ${nf.format(t.ok)}</span><span><i class="lp"></i>Unread ${nf.format(t.pending)}</span><span><i class="lb"></i>Problems ${nf.format(t.problems)}</span></p>
        <div class="row2"><span>${run ? "Scanning" : "Left to read"}</span><b>${bytes(t.pending_bytes)}${run ? (o.eta_s ? " · about " + dur(o.eta_s) : " · estimating") : ""}</b></div></div></div>
      <h2 class="mt">Data read per hour, last 24 h</h2><div class="trend" id="trend"></div>
      <div class="row2 mt12"><span>Next scan</span><b>${esc(o.next_scan || "–")}</b></div>
      <div class="row2"><span>Next report email</span><b>${esc(o.next_report || "–")}</b></div>
      <p class="note">${run || o.targeted_running ? "Running: " + esc(o.running_labels.join(", ")) + ". " : ""}${run || o.targeted_running ? '<button class="btn sm" id="stopAll" type="button">Stop all scans</button> ' : ""}${ls ? `Last finished scan ${clock(ls.start)} → ${clock(ls.end)}: ${nf.format(ls.read)} files, ${bytes(ls.bytes)}${ls.deadline_hit ? " (stopped at time limit)" : ""}.` : ""}</p>
      ${o.bad_roots.length ? `<p class="note neg">Unreachable: ${esc(o.bad_roots.join(", "))}</p>` : ""}</div>
    <div class="card"><h2>Needs attention <span class="mono">${nf.format(t.problems)}</span></h2>
      ${rows.length ? `<ul class="attn">${rows.map(r => `<li data-p="${esc(r.path)}" tabindex="0">${status(r.status)}${fileCell(r.path)}<span class="meta">${bytes(r.size)}</span></li>`).join("")}</ul>${t.problems > rows.length ? '<a class="more" href="#/problems">See all ' + nf.format(t.problems) + " →</a>" : ""}` : `<p class="empty">${t.pending ? "Nothing wrong yet. The scan is still reading." : "Nothing to fix."}</p>`}</div>
  </div>
  <div class="card"><h2>Drives</h2><div class="rings">${o.drives.map(d => `<figure>${ring(d.ok, d.problems, d.files, 92, checkedPct(d.files, d.pending), "checked")}<figcaption><b>${esc(d.drive.toUpperCase())}:</b>${nf.format(d.files)} files · ${bytes(d.bytes)}${d.problems ? `<span class="neg">${nf.format(d.problems)} ${d.problems === 1 ? "problem" : "problems"}</span>` : ""}</figcaption></figure>`).join("")}</div></div>
  <div class="grid two">
    <div class="card flush"><table><thead><tr><th>Drive</th><th class="num">Files</th><th class="num hide-s">Size</th><th class="num">OK</th><th class="num">Problems</th><th class="num hide-s">Pending</th><th>Checked</th></tr></thead><tbody>
    ${o.drives.map(d => `<tr><td class="mono">${esc(d.drive.toUpperCase())}</td><td class="num">${nf.format(d.files)}</td><td class="num hide-s">${bytes(d.bytes)}</td><td class="num">${nf.format(d.ok)}</td><td class="num${d.problems ? ' neg' : ''}">${nf.format(d.problems)}</td><td class="num hide-s">${nf.format(d.pending)}</td><td class="barcell">${sbar(d.ok, d.pending, d.problems, d.files)}</td></tr>`).join("")}
    </tbody></table></div>
    <div class="card"><h2>Just checked</h2><table class="feed"><tbody>
    ${o.recent.map(r => `<tr><td>${status(r.status)}</td><td>${fileCell(r.path)}</td><td class="num">${ago(r.checked)}</td></tr>`).join("") || '<tr><td class="empty">Nothing yet</td></tr>'}
    </tbody></table></div>
  </div>`;
  drawTrend(o); paintSys(); paintSto();
  if ($("#stopAll")) arm($("#stopAll"), "Confirm stop", async () => { await post("/api/stop", { which: "all" }); toast("Stopped. Files that were mid-read are re-read next time."); });
  document.querySelectorAll(".attn li").forEach(li => {
    const open = () => openDrawer(rows.find(r => r.path === li.dataset.p), li);
    li.onclick = open; li.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } };
  });
}

/* ---------- detail drawer ---------- */
let drawerFrom = null, drawerRow = null;
function openDrawer(r, from) {
  if (!r) return;
  drawerFrom = from; drawerRow = r;
  const d = $("#drawer"), parts = rel(r.path).split("/"), base = parts.pop();
  d.innerHTML = `<button class="btn sm x" type="button" id="dClose" aria-label="Close">Close <kbd>Esc</kbd></button>
    <h2 id="dTitle">${esc(base)}</h2>${status(r.status)}${sevBadge(r)}
    <div class="fullpath">${esc(r.path)}</div>
    <div class="dact"><button class="btn sm" type="button" id="dCopy">Copy path</button><span id="dLinks" class="dlinks"></span><button class="btn sm" type="button" id="dRe">Re-check</button>${last?.arr && ["ZERO", "TINY", "ERROR"].includes(r.status) ? '<button class="btn sm" type="button" id="dRep"><span>Replace via Sonarr/Radarr</span></button>' : ""}</div>
    ${last?.arr && ["ZERO", "TINY", "ERROR"].includes(r.status) ? '<p class="note">Replace deletes this file through Sonarr or Radarr and searches for a new copy.</p>' : ""}
    <p class="hint">${esc(HINT[r.status] || "")}</p>
    <dl class="dl"><dt>Drive</dt><dd class="mono">${esc(drive(r.path))}</dd><dt>Folder</dt><dd>${esc(parts.join(" / "))}</dd><dt>Size</dt><dd class="mono">${bytes(r.size)}</dd>
    <dt>Length</dt><dd class="mono">${r.duration ? dur(r.duration) : "–"}</dd><dt>First seen</dt><dd>${clock(r.first_seen)}</dd><dt>Last checked</dt><dd>${clock(r.checked)} (${ago(r.checked)})</dd>
    ${dmg(r) ? `<dt>How bad</dt><dd>${esc(dmgLine(dmg(r)))}</dd>` : ""}<dt>Detail</dt><dd class="mono">${esc(r.detail || "–")}</dd></dl>`;
  d.hidden = false; $("#scrim").hidden = false; $("#dClose").focus();
  mediaButtons(r.path).then(h => { if (drawerRow === r && $("#dLinks")) $("#dLinks").innerHTML = h; });
  $("#dClose").onclick = closeDrawer; $("#scrim").onclick = closeDrawer;
  $("#dCopy").onclick = async () => { try { await navigator.clipboard.writeText(r.path); toast("Path copied"); } catch { toast("Copy failed: select the path above instead", true); } };
  $("#dRe").onclick = async () => { await recheck(r); closeDrawer(); };
  if ($("#dRep")) arm($("#dRep"), "Confirm: delete + re-search", async () => { await post("/api/replace", { path: r.path }); toast("Replacement requested. Sonarr/Radarr will search for a new copy."); closeDrawer(); setTimeout(() => { if (view === "problems") drawProblems(); }, 6000); });
}
function closeDrawer() { $("#drawer").hidden = true; $("#scrim").hidden = true; drawerFrom?.focus?.(); drawerFrom = drawerRow = null; }
document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("#drawer").hidden) closeDrawer(); });

/* ---------- problems ---------- */
const pf = { status: "", drive: "", q: "", offset: 0 };
let prow = [], psel = -1;
async function drawProblems() {
  const v = $("#view");
  if (v.dataset.v !== "problems") return;
  const d = await api("/api/problems?" + new URLSearchParams({ ...pf, offset: String(pf.offset) }));
  if (v.dataset.v !== "problems") return;
  prow = d.rows; psel = Math.min(psel, prow.length - 1);
  const pages = Math.max(Math.ceil(d.total / 100), 1), page = pf.offset / 100 + 1;
  const drives = (last?.drives || []).map(x => x.drive);
  v.innerHTML = `
  <div class="tools">
    ${["", "ZERO", "TINY", "ERROR"].map(s => `<button class="fchip" data-st="${s}" aria-pressed="${pf.status === s}">${s ? LBL[s] : "All"}</button>`).join("")}
    <select id="fdrive" aria-label="Drive"><option value="">All drives</option>${drives.map(x => `<option value="${esc(x)}" ${pf.drive === x ? "selected" : ""}>${esc(x.toUpperCase())}</option>`).join("")}</select>
    <input id="fq" type="search" placeholder="Search path" value="${esc(pf.q)}" aria-label="Search path"> <kbd>/</kbd>
    <span class="note ml-auto"><kbd>J</kbd><kbd>K</kbd> move · <kbd>Enter</kbd> details · <kbd>R</kbd> re-check · <a href="#" id="csv">export view</a></span>
  </div>
  <div class="card flush"><table><thead><tr><th>Status</th><th>Drive</th><th>File</th><th class="num hide-s">Size</th><th class="num hide-s">Length</th><th class="hide-s">Checked</th><th class="hide-s">Detail</th><th></th></tr></thead><tbody>
  ${prow.map((r, i) => `<tr class="clickable" data-i="${i}" ${i === psel ? 'aria-selected="true"' : ""}><td>${status(r.status)}${sevBadge(r)}</td><td class="mono">${esc(drive(r.path))}</td><td>${fileCell(r.path)}</td><td class="num hide-s">${bytes(r.size)}</td><td class="num hide-s">${r.duration ? dur(r.duration) : "–"}</td><td class="nowrap hide-s">${ago(r.checked)}</td><td class="det hide-s">${esc((r.detail || "").slice(0, 140))}</td><td class="hide-s"><button class="btn sm" data-re="${i}" type="button">Re-check</button></td></tr>`).join("") || `<tr><td colspan="8" class="empty">No problems match. ${d.total ? "" : "Nothing flagged."}</td></tr>`}
  </tbody></table></div>
  <div class="pager"><span class="mono">${nf.format(d.total)} files</span><button class="btn sm" id="prev" ${page <= 1 ? "disabled" : ""}>Prev</button><span class="mono">Page ${page} of ${pages}</span><button class="btn sm" id="next" ${page >= pages ? "disabled" : ""}>Next</button></div>`;
  v.querySelectorAll(".fchip").forEach(b => b.onclick = () => { pf.status = b.dataset.st; pf.offset = 0; drawProblems(); });
  $("#fdrive").onchange = e => { pf.drive = e.target.value; pf.offset = 0; drawProblems(); };
  let qt; $("#fq").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { pf.q = e.target.value; pf.offset = 0; drawProblems().then(() => { const i = $("#fq"); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }); }, 300); };
  $("#prev").onclick = () => { pf.offset -= 100; drawProblems(); };
  $("#next").onclick = () => { pf.offset += 100; drawProblems(); };
  v.querySelectorAll("[data-re]").forEach(b => b.onclick = () => recheck(+b.dataset.re));
  v.querySelectorAll("tbody tr[data-i]").forEach(tr => tr.onclick = e => { if (!e.target.closest("button")) { psel = +tr.dataset.i; markSel(); openDrawer(prow[psel], tr); } });
  $("#csv").onclick = e => {
    e.preventDefault();
    const q = c => '"' + String(c ?? "").replace(/"/g, '""') + '"';
    const csv = "status,path,size_bytes,duration_s,detail,severity,plays_clean_until,error_count\n" + prow.map(r => { const d = dmg(r); return [r.status, rel(r.path), r.size, r.duration ? Math.round(r.duration) : "", r.detail, d ? d.sev : "", d ? clock2(d.first) : "", d ? d.n : ""].map(q).join(","); }).join("\n");
    const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: "media-check-view.csv" });
    a.click(); URL.revokeObjectURL(a.href);
  };
}
function markSel() { document.querySelectorAll("tbody tr[data-i]").forEach(tr => tr.setAttribute("aria-selected", String(+tr.dataset.i === psel))); document.querySelector('tr[aria-selected="true"]')?.scrollIntoView({ block: "nearest" }); }
async function recheck(x) {
  const r = typeof x === "number" ? prow[x] : x; if (!r) return;
  try { await post("/api/recheck", { path: r.path }); toast("Re-check started. The result shows on the Scans page and here when it finishes."); if (view === "problems") drawProblems(); else refreshState(); } catch (e) { toast(e.message, true); }
}
document.addEventListener("keydown", e => {
  if (view !== "problems" || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "/" && document.activeElement.tagName !== "INPUT") { e.preventDefault(); $("#fq")?.focus(); return; }
  if (document.activeElement.tagName === "INPUT" || document.activeElement.tagName === "SELECT") return;
  if (e.key === "j") { psel = Math.min(psel + 1, prow.length - 1); markSel(); }
  else if (e.key === "k") { psel = Math.max(psel - 1, 0); markSel(); }
  else if (e.key === "r" && psel >= 0) recheck(psel);
  else if (e.key === "Enter" && psel >= 0) openDrawer(prow[psel], document.querySelector('tr[aria-selected="true"]'));
});

/* ---------- reports ---------- */
async function drawReports() {
  const v = $("#view"), list = await api("/api/reports");
  if (v.dataset.v !== "reports") return;
  v.innerHTML = `<div class="card flush"><table><thead><tr><th>Report</th><th>Created</th><th class="num">Problems</th><th class="num hide-s">Size</th><th></th></tr></thead><tbody>
  ${list.map(r => `<tr><td class="mono">${esc(r.name)}</td><td>${clock(r.mtime)}</td><td class="num${r.rows ? " neg" : ""}">${r.rows == null ? "–" : nf.format(r.rows)}</td><td class="num hide-s">${bytes(r.bytes)}</td><td><a class="btn sm" href="/api/reports/${encodeURIComponent(r.name)}">Download CSV</a></td></tr>`).join("") || '<tr><td colspan="5" class="empty">No reports yet. The first is emailed on Wednesday at 12:00, or press “Send report now”.</td></tr>'}
  </tbody></table></div>
  <p class="note mt12">Each report is the full list of problem files at that time, as emailed.</p>`;
}

/* ---------- routing ---------- */
let view = "";
function route() {
  view = (location.hash.match(/^#\/(\w+)/) || [])[1];
  if (view === "about") view = "health";
  if (!ROUTES.includes(view)) view = "overview";
  $("#view").dataset.v = view;
  document.querySelectorAll(".tabs a").forEach(a => a.dataset.tab === view ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  if (matchMedia("(max-width:900px)").matches) document.querySelector(".tabs a[aria-current]")?.scrollIntoView({inline: "center", block: "nearest"});
  $("#crumb").textContent = view[0].toUpperCase() + view.slice(1);
  closeDrawer(); $("#view").innerHTML = '<div class="card"><div class="skel w1"></div><div class="skel w2"></div><div class="skel w3"></div><div class="skel w2"></div></div>';
  if (view === "overview" && last) { (attn ? Promise.resolve() : api("/api/problems").then(a => attn = a)).then(() => drawOverview(last)); }
  if (view === "problems") drawProblems().catch(e => toast(e.message, true));
  if (view === "reports") drawReports().catch(e => toast(e.message, true));
  if (view === "library" && !location.hash.split("/")[2]) lib.rows = null;
  if (view === "library") (location.hash.split("/")[2] ? drawTitle(decodeURIComponent(location.hash.split("/")[2])) : drawLibrary()).catch(e => toast(e.message, true));
  if (view === "scans") drawScans().catch(e => toast(e.message, true));
  if (view === "seerr") drawSeerr().catch(e => toast(e.message, true));
  if (view === "replace") drawReplace().catch(e => toast(e.message, true));
  if (view === "settings") drawSettings();
  if (view === "logs") drawLogs().catch(e => toast(e.message, true));
  if (view === "tasks") { tkKey = ""; drawTasks().catch(e => toast(e.message, true)); }
  if (view === "storage") { stKey = ""; drawStorage().catch(e => toast(e.message, true)); }
  if (view === "health") drawHealth().catch(e => toast(e.message, true));
  if (view === "events") drawEvents().catch(e => toast(e.message, true));
  if (view === "backup") drawBackup().catch(e => toast(e.message, true));
  if (view === "updates") drawUpdates().catch(e => toast(e.message, true));
  if (view === "overview" || view === "scans") loadSys().catch(() => {});
  if (view === "overview") loadSto().catch(() => {});
}
addEventListener("hashchange", route);
loadRoots().then(refreshState).then(route);
let rtimer, setRefresh;
setRefresh = s => { clearInterval(rtimer); if (s > 0) rtimer = setInterval(refreshState, s * 1000); };
setRefresh(+((() => { try { return localStorage.getItem("mc-refresh"); } catch { return null; } })() ?? 5));
setInterval(() => { if (lastOk) $("#updated").textContent = "Updated " + ago(lastOk / 1000); }, 1000);


/* ---------- scans: run now, stop, schedules ---------- */
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const TOP = "*";
const pick = { path: TOP, dirs: null };
const sched = { days: [4], at: "03:00", force: true };
const refreshText = h => { const bits = [h.added && `${nf.format(h.added)} new`, h.moved && `${nf.format(h.moved)} moved`, h.changed && `${nf.format(h.changed)} changed`, h.removed && `${nf.format(h.removed)} gone`].filter(Boolean); return (bits.length ? bits.join(", ") : "no changes") + " · " + nf.format(h.seen || 0) + " files" + (h.unreachable?.length ? " · couldn't reach " + h.unreachable.map(r => shortPath(r)).join(", ") : ""); };
const shortPath = p => { if (p === TOP || p === "all drives") return "All drives"; const r = rootOf(p); return r ? r.label.toUpperCase() + ":" + p.slice(r.path.length) : p; };
async function browseTo(p) { try { const d = await api("/api/browse?" + new URLSearchParams({ path: p })); pick.path = d.path; pick.dirs = d.dirs; } catch (e) { toast(e.message, true); } }
function crumbsFor(p) {
  const r = p === TOP ? null : rootOf(p), parts = r ? p.slice(r.path.length).split("/").filter(Boolean) : [], out = [`<button class="lnk" data-go="${TOP}">All drives</button>`];
  if (r) out.push(`<button class="lnk" data-go="${esc(r.path)}">${esc(r.label.toUpperCase())}:</button>`);
  parts.forEach((x, i) => out.push(`<button class="lnk" data-go="${esc(r.path + "/" + parts.slice(0, i + 1).join("/"))}">${esc(x)}</button>`));
  return out.join(" / ");
}
const estText = (e, force) => {
  if (!e) return "";
  const n = force ? e.files : e.pending, b = force ? e.bytes : e.pending_bytes;
  if (!n) return "Nothing unread here. Tick “Re-read” to check it again.";
  return `${nf.format(n)} ${n === 1 ? "file" : "files"} · ${bytes(b)} to read · about ${dur(b / e.rate_bps)}` + (e.problems ? ` · ${e.problems} known ${e.problems === 1 ? "problem" : "problems"}` : "");
};
const driveTile = d => `<button class="dtile" type="button" data-drive="${esc(d.drive)}" aria-pressed="${pick.path === rootPath(d.drive)}"><span class="dl"><b>${esc(d.drive.toUpperCase())}:</b><span class="mono">${bytes(d.bytes)}</span></span>${sbar(d.ok, d.pending, d.problems, d.files)}<small>${d.problems ? `<span class="neg">${d.problems} ${d.problems === 1 ? "problem" : "problems"}</span> · ` : ""}${nf.format(d.pending)} unread</small></button>`;
function runningCard(o, sc) {
  const t = o.targeted, run = o.running.length, tr = o.targeted_running, tt = o.totals, now = Date.now() / 1000;
  const tb = t?.total_bytes || 0, eff = Math.min(tb, (t?.done_bytes || 0) + sc.inflight_bytes), tpct = tb ? eff / tb * 100 : 0;
  const tEta = t && t.state === "running" && eff > 0 && now > t.started ? (now - t.started) * (tb - eff) / eff : null;
  return `<h2>Status <span class="badge ${run || tr ? "info" : "mute"}">${run || tr ? "Running" : "Idle"}</span></h2>
      <p class="note sysline" id="sysLine"></p>
      ${!run && !tr ? `<p class="say">No scan is running.</p><p class="note">${tt.pending ? `${nf.format(tt.pending)} files (${bytes(tt.pending_bytes)}) are still unread. The next scheduled scan is ${esc(o.next_scan || "not set")}.` : "Every file has been read."}</p>${tt.pending ? '<div class="dact"><button class="btn" id="startAll" type="button">Start scan of unread files</button></div>' : ""}` : ""}
      ${run ? `<div class="row2"><span>${esc(o.running_labels.filter(l => l !== "Folder/drive scan").join(", "))}</span><b>${nf.format(tt.pending)} files unread</b></div>${sbar(tt.ok, tt.pending, tt.problems, tt.files)}<div class="row2"><span>Estimated time left</span><b>${o.eta_s ? dur(o.eta_s) : "estimating"}</b></div><button class="btn sm" id="stopFull" type="button">Stop full scan</button>` : ""}
      ${tr && t?.refresh && t.state === "running" ? `<div class="row2${run ? " mt12" : ""}"><span>Refreshing file list: ${esc(shortPath(t.path))}</span><b>working…</b></div><p class="note">Looking at which files exist where. Nothing is being read, so this only takes a minute or two per drive.</p>` : tr || o.queued ? `<div class="row2${run ? " mt12" : ""}"><span>${t?.path ? esc(shortPath(t.path)) : "Queued scan"}</span><b>${t?.state === "running" ? tpct.toFixed(1) + "% · " + nf.format(t.done) + " / " + nf.format(t.total) + " files" : "starting"}</b></div>${t?.state === "running" ? sbar(eff, tb - eff, 0, tb) + `<div class="row2"><span>Estimated time left</span><b>${tEta == null ? "estimating" : dur(tEta)}</b></div>` : ""}<p class="note">${o.queued ? nf.format(o.queued) + " more waiting. " : ""}</p><button class="btn sm" id="stopT" type="button">Stop folder/drive scans</button>` : ""}
      <h2 class="mt">Queue</h2>
      <table class="qt"><tbody>${sc.queue.map((q, i) => `<tr><td class="mono">${i + 1}</td><td>${esc(shortPath(q.path))}</td><td class="note">${q.refresh ? "refresh file list" : q.force ? "re-read" : "new files only"}</td></tr>`).join("")}
        ${o.drives.filter(d => d.pending).map(d => `<tr><td class="mono">${esc(d.drive.toUpperCase())}:</td><td>${nf.format(d.pending)} unread files</td><td class="note">${bytes(d.pending_bytes)}</td></tr>`).join("") || (sc.queue.length ? "" : '<tr><td colspan="3" class="empty">Queue is empty.</td></tr>')}</tbody></table>
      ${sc.reading.length ? `<h2 class="mt">Reading now</h2><ul class="reading">${sc.reading.map(r => `<li>${fileCell(r.path)}<span class="rl">${sbar(r.frac * 100, (1 - r.frac) * 100, 0, 100)}<span class="mono">${Math.round(r.frac * 100)}%</span></span></li>`).join("")}</ul>` : ""}
      ${t && !tr && t.state && t.state !== "running" ? `<p class="note mt12">${t.refresh ? "Last file list refresh" : "Last folder scan"}: ${esc(shortPath(t.path || "?"))} — ${t.state === "done" ? (t.refresh ? refreshText(t) : nf.format(t.done) + " files read, " + nf.format(t.problems || 0) + " problems") : esc(t.state) + (t.error ? ": " + esc(t.error) : "")} (${ago(t.end)}).</p>` : ""}
      <p class="note mt12">Stopping is safe: a file that was half-read just stays unread and is picked up again later.</p>`;
}
function bindRunning() {
  paintSys();
  if ($("#startAll")) arm($("#startAll"), "Confirm: start", async () => { await post("/api/scan-now"); toast("Scan started"); setTimeout(drawScans, 2000); });
  if ($("#stopFull")) arm($("#stopFull"), "Confirm stop", async () => { await post("/api/stop", { which: "full" }); toast("Full scan stopped"); drawScans(); });
  if ($("#stopT")) arm($("#stopT"), "Confirm stop", async () => { await post("/api/stop", { which: "targeted" }); toast("Folder/drive scans stopped and queue cleared"); drawScans(); });
}
setInterval(async () => {       // live progress: only the status card is repainted, and not while a Stop/Start button is armed
  if (view !== "scans" || document.hidden || !$("#running") || $("#running [data-armed]") || !last || !(last.running.length || last.targeted_running || last.queued)) return;
  try {
    const [o, sc] = await Promise.all([api("/api/overview"), api("/api/scans")]);
    if (view === "scans" && $("#running") && !$("#running [data-armed]")) { $("#running").innerHTML = runningCard(o, sc); bindRunning(); }
  } catch {}
}, 3000);
async function drawScans() {
  const v = $("#view");
  if (v.dataset.v !== "scans") return;
  if (!pick.dirs) await browseTo(pick.path);
  const sel = pick.path !== TOP;
  const [o, list, sc, est] = await Promise.all([api("/api/overview"), api("/api/schedules"), api("/api/scans"), sel ? api("/api/path-info?" + new URLSearchParams({ path: pick.path })).catch(() => null) : null]);
  if (v.dataset.v !== "scans") return;
  const nextRun = x => { const h = x.at.split(":"); const n = new Date(); for (let i = 0; i < 8; i++) { const d = new Date(n.getTime() + i * 864e5); if (x.days.includes((d.getDay() + 6) % 7)) { d.setHours(+h[0], +h[1], 0, 0); if (d > n) return clock(d / 1000); } } return "–"; };
  const hist = [...sc.history.map(h => ({ t: h.end, what: h.kind === "weekly" ? "Weekly scan" : "Scan of unread files", n: h.read, b: h.bytes, d: h.end - h.start, bad: 0, res: h.deadline_hit ? "Stopped at time limit" : "Finished" })),
    ...sc.targeted_history.map(h => h.refresh ? ({ t: h.end, what: "Refreshed " + shortPath(h.path), rf: 1, d: h.end - h.started, warn: !!h.unreachable?.length, res: refreshText(h) }) : ({ t: h.end, what: shortPath(h.path), n: h.done, b: h.bytes || 0, d: h.end - h.started, bad: h.problems || 0, res: h.problems ? h.problems + (h.problems === 1 ? " problem" : " problems") : "No problems" }))].sort((a, b) => b.t - a.t).slice(0, 10);
  v.innerHTML = `
  <div class="dtiles">${o.drives.map(driveTile).join("")}</div>
  <div class="grid two">
    <div class="card"><h2>Scan a drive or folder</h2>
      <p class="crumbline">${crumbsFor(pick.path)}</p>
      <div class="folders">${(pick.dirs || []).map(d => `<button class="folder" data-dir="${esc(d)}" type="button">${pick.path === TOP ? esc(d.toUpperCase()) + ":" : esc(d)}</button>`).join("") || '<span class="note">No sub-folders here.</span>'}</div>
      <label class="check"><input type="checkbox" id="force" ${sched.force ? "checked" : ""}> Re-read files that were already checked</label>
      <p class="est" id="est">${sel ? esc(estText(est, sched.force)) : "Pick a drive above, or browse to a folder."}</p>
      <div class="dact"><button class="btn" id="scanGo" type="button" ${sel ? "" : "disabled"}>${sel ? "Scan " + esc(shortPath(pick.path)) : "Scan now"}</button><button class="btn" id="refGo" type="button" ${sel ? "" : "disabled"} title="Look at which files exist where, without reading them">${sel ? "Refresh file list for " + esc(shortPath(pick.path)) : "Refresh file list"}</button><button class="btn" id="refAll" type="button" title="Look at which files exist where on every drive, without reading them">Refresh all drives</button></div>
      <h2 class="mt">Schedule it</h2>
      <div class="chips" role="group" aria-label="Days">${DAYS.map((d, i) => `<button class="fchip" type="button" data-day="${i}" aria-pressed="${sched.days.includes(i)}">${d}</button>`).join("")}</div>
      <div class="chips mt12" role="group" aria-label="Day presets"><button class="lnk" type="button" data-preset="0,1,2,3,4">Weekdays</button><button class="lnk" type="button" data-preset="5,6">Weekends</button><button class="lnk" type="button" data-preset="0,1,2,3,4,5,6">Every day</button></div>
      <div class="tools mt12"><label>At <input id="at" type="time" value="${esc(sched.at)}"></label><button class="btn" id="schedAdd" type="button" ${sel ? "" : "disabled"}>Add schedule${sel ? " for " + esc(shortPath(pick.path)) : ""}</button></div>
    </div>
    <div class="card" id="running">${runningCard(o, sc)}</div>
  </div>
  <h2 class="sec">Schedules</h2>
  <div class="card flush"><table><thead><tr><th>Folder</th><th>Days</th><th>Time</th><th class="hide-s">Re-read</th><th class="hide-s">Next run</th><th class="hide-s">Last run</th><th></th></tr></thead><tbody>
  ${list.map(x => `<tr><td class="mono">${esc(shortPath(x.path))}</td><td>${x.days.length === 7 ? "Every day" : x.days.map(d => DAYS[d]).join(" ")}</td><td class="mono">${esc(x.at)}</td><td class="hide-s">${x.force ? "yes" : "new files only"}</td><td class="hide-s">${x.enabled ? nextRun(x) : "paused"}</td><td class="hide-s">${x.last_run ? ago(x.last_run) : "never"}</td><td class="nowrap"><button class="btn sm" data-rn="${esc(x.path)}" data-rf="${x.force}" type="button">Run now</button> <button class="btn sm" data-tg="${x.id}" data-en="${x.enabled ? 0 : 1}" type="button">${x.enabled ? "Pause" : "Resume"}</button> <button class="btn sm" data-del="${x.id}" type="button">Delete</button></td></tr>`).join("") || '<tr><td colspan="7" class="empty">No schedules yet. Pick a folder above, choose days and a time, then Add schedule.</td></tr>'}
  </tbody></table></div>
  <h2 class="sec">Recent scans</h2>
  <div class="card flush"><table><thead><tr><th>What</th><th>Finished</th><th class="num">Files read</th><th class="num hide-s">Data</th><th class="hide-s">Took</th><th>Result</th></tr></thead><tbody>
  ${hist.map(h => `<tr><td>${esc(h.what)}</td><td>${ago(h.t)}</td><td class="num">${h.rf ? "–" : nf.format(h.n)}</td><td class="num hide-s">${h.rf ? "–" : bytes(h.b)}</td><td class="hide-s">${dur(h.d)}</td><td><span class="badge ${h.bad ? "bad" : h.warn || h.res === "Stopped at time limit" ? "warn" : "ok"}">${esc(h.res)}</span></td></tr>`).join("") || '<tr><td colspan="6" class="empty">No finished scans yet.</td></tr>'}
  </tbody></table></div>`;
  const setEst = () => { if (sel) $("#est").textContent = estText(est, sched.force); };
  v.querySelectorAll("[data-go]").forEach(b => b.onclick = async () => { await browseTo(b.dataset.go); drawScans(); });
  v.querySelectorAll("[data-dir]").forEach(b => b.onclick = async () => { await browseTo(pick.path === TOP ? rootPath(b.dataset.dir) : pick.path + "/" + b.dataset.dir); drawScans(); });
  v.querySelectorAll("[data-drive]").forEach(b => b.onclick = async () => { await browseTo(rootPath(b.dataset.drive)); drawScans(); });
  $("#force").onchange = e => { sched.force = e.target.checked; setEst(); };
  $("#at").onchange = e => sched.at = e.target.value;
  const setDays = ds => { sched.days = ds; v.querySelectorAll("[data-day]").forEach(b => b.setAttribute("aria-pressed", String(ds.includes(+b.dataset.day)))); };
  v.querySelectorAll("[data-day]").forEach(b => b.onclick = () => { const i = +b.dataset.day; setDays(sched.days.includes(i) ? sched.days.filter(x => x !== i) : [...sched.days, i].sort()); });
  v.querySelectorAll("[data-preset]").forEach(b => b.onclick = () => setDays(b.dataset.preset.split(",").map(Number)));
  $("#scanGo").onclick = async () => { try { await post("/api/scan-path", { path: pick.path, force: sched.force }); toast("Scan queued: " + shortPath(pick.path)); setTimeout(drawScans, 1500); } catch (e) { toast(e.message, true); } };
  const refresh = async body => { try { await post("/api/refresh-list", body); toast("File list refresh queued"); setTimeout(drawScans, 1500); } catch (e) { toast(e.message, true); } };
  $("#refGo").onclick = () => refresh({ path: pick.path });
  $("#refAll").onclick = () => refresh({ all: true });
  $("#schedAdd").onclick = async () => { try { await post("/api/schedules", { path: pick.path, force: sched.force, days: sched.days, at: sched.at }); toast("Schedule added"); drawScans(); } catch (e) { toast(e.message, true); } };
  v.querySelectorAll("[data-rn]").forEach(b => b.onclick = async () => { try { await post("/api/scan-path", { path: b.dataset.rn, force: b.dataset.rf === "1" }); toast("Scan queued: " + shortPath(b.dataset.rn)); setTimeout(drawScans, 1500); } catch (e) { toast(e.message, true); } });
  bindRunning();
  v.querySelectorAll("[data-tg]").forEach(b => b.onclick = async () => { await post("/api/schedule-toggle", { id: +b.dataset.tg, enabled: !!+b.dataset.en }); drawScans(); });
  v.querySelectorAll("[data-del]").forEach(b => arm(b, "Confirm delete", async () => { await post("/api/schedule-delete", { id: +b.dataset.del }); drawScans(); }));
}

/* ---------- seerr ---------- */
const titleOf = p => { const m = p.match(/^(.*?\{(?:tmdb|tvdb)-\d+\})/); return (m ? m[1] : p.replace(/\/[^/]*$/, "")).split("/").pop().replace(/\s*\{(?:tmdb|tvdb)-\d+\}/, ""); };
const epOf = p => { const m = p.match(/S(\d+)E(\d+)/i); return m ? ` S${+m[1]}E${+m[2]}` : ""; };
const issueLink = (z, id) => z.status?.public_url ? `<a class="iss mono" href="${esc(z.status.public_url.replace(/\/$/, ""))}/issues/${+id}" target="_blank" rel="noopener">#${+id}</a>` : `<span class="mono">#${+id}</span>`;
const RES = { "problem found": ["bad", "Problem found"], "file OK": ["ok", "File fine"], "file not found": ["warn", "File not found"] };
async function drawSeerr() {
  const v = $("#view"), z = await api("/api/seerr");
  if (v.dataset.v !== "seerr") return;
  const st = z.status, ok = st && st.ok, state = !z.configured ? ["mute", "Not set up"] : !st ? ["info", "Waiting for first sync"] : ok ? ["ok", "Connected"] : ["bad", "Not connecting"];
  const pv = z.preview || [];
  v.innerHTML = `
  <div class="grid two">
    <div class="card"><h2>Connection</h2>
      <div class="row2"><span>Seerr</span><b><span class="badge ${state[0]}">${state[1]}</span></b></div>
      <div class="row2"><span>Last check</span><b>${st ? ago(st.last_sync) : "–"} <small class="faint">every minute</small></b></div>
      ${st && !ok ? `<p class="note neg">${esc(st.error)}</p>` : ""}
      <div class="dact"><button class="btn" id="syncBtn" type="button" ${z.configured ? "" : "disabled"}>Check now</button>${st?.public_url ? ` <a class="btn" href="${esc(st.public_url)}" target="_blank" rel="noopener">Open Seerr</a>` : ""}</div>
      <p class="note mt12">Someone reports a problem in Seerr: that movie or episode is re-read straight away. The scan finds a problem: an issue is opened in Seerr, one per movie or episode.</p>
    </div>
    <div class="card"><h2>What it does</h2>
      <div class="chips" role="group" aria-label="Mode"><button class="fchip" id="mDry" type="button" aria-pressed="${!z.live}">Dry run</button><button class="fchip" id="mLive" type="button" aria-pressed="${z.live}"><span>Live</span></button></div>
      <p class="note">${z.live ? "Live: Media check posts to Seerr, which notifies the people Seerr is set to notify." : "Dry run: it reads Seerr and re-reads files, but posts nothing."}</p>
      <label class="check opt"><input type="checkbox" id="oComment" ${z.comment ? "checked" : ""}> Comment on reported issues with the result</label>
      <label class="check opt"><input type="checkbox" id="oOpen" ${z.auto_open ? "checked" : ""}> Open an issue when the scan finds a problem</label>
      <label class="check opt"><input type="checkbox" id="oResolve" ${z.resolve ? "checked" : ""}> Resolve the issue once a replacement has been checked</label>
    </div>
  </div>
  <div class="card flush"><h2 class="ch">${z.live && z.auto_open ? "Waiting to be opened" : "Would be opened"} <span class="count2">${pv.length}</span></h2><table><thead><tr><th>Title</th><th>Problem</th><th class="num">Files</th><th class="hide-s">Drive</th></tr></thead><tbody>
    ${pv.slice(0, 15).map(r => `<tr><td>${esc(r.name)}${r.season ? ` S${r.season}E${r.episode}` : ""}</td><td><span class="badge ${CLS[r.status]}">${LBL[r.status]}</span></td><td class="num">${r.files}</td><td class="hide-s mono">${esc(drive(r.path))}:</td></tr>`).join("") || `<tr><td colspan="4" class="empty">${z.auto_open ? "Nothing waiting: every problem found is already in Seerr or recorded." : "Opening issues is switched off."}</td></tr>`}
    ${pv.length > 15 ? `<tr><td colspan="4" class="empty">and ${pv.length - 15} more</td></tr>` : ""}</tbody></table></div>
  <div class="grid two">
    <div class="card flush"><h2 class="ch">Opened by Media check</h2><table><thead><tr><th>Title</th><th>Issue</th><th>When</th></tr></thead><tbody>
    ${z.opened.map(r => `<tr><td>${esc(titleOf(r.path) + epOf(r.path))}</td><td>${issueLink(z, r.issue_id)}</td><td>${ago(r.created)}</td></tr>`).join("") || '<tr><td colspan="3" class="empty">None yet.</td></tr>'}</tbody></table></div>
    <div class="card flush"><h2 class="ch">Reported in Seerr</h2><table><thead><tr><th>Issue</th><th>Title</th><th>Result</th><th>When</th></tr></thead><tbody>
    ${z.handled.map(r => { const [head, rest = ""] = r.result.split(" · "), key = Object.keys(RES).find(k => head.startsWith(k)), np = /not posted/.test(r.result); return `<tr><td>${issueLink(z, r.issue_id)}</td><td>${esc(rest.replace(/ \(not posted\)$/, ""))}</td><td><span class="badge ${key ? RES[key][0] : "mute"}">${key ? RES[key][1] : esc(head)}</span>${np ? ' <span class="badge mute">not posted</span>' : ""}</td><td class="nowrap">${ago(r.handled)}</td></tr>`; }).join("") || '<tr><td colspan="4" class="empty">No reported issues handled yet.</td></tr>'}</tbody></table></div>
  </div>
  <div class="card"><h2>Backlog</h2>
    <p class="say">${nf.format(z.backlog)} problem ${z.backlog === 1 ? "file was" : "files were"} already known when the link started.</p>
    <p class="note">They were recorded, not announced, so Seerr isn't flooded. Opening them sends up to 10 issues a minute, one per movie or episode, and they appear to anyone Seerr notifies.</p>
    <div class="dact"><button class="btn" id="backBtn" type="button" ${z.backlog && z.live ? "" : "disabled"}>Open issues for the backlog</button></div>
    ${z.live ? "" : '<p class="note">Go live first.</p>'}
  </div>`;
  const setOpt = (k, on) => post("/api/seerr-settings", { [k]: on }).then(() => { toast({ comment: ["Will comment on reported issues", "Won't comment on reported issues"], auto_open: ["Will open issues for new problems", "Won't open issues for new problems"], resolve: ["Will resolve issues once a replacement is checked", "Won't resolve issues automatically"] }[k][on ? 0 : 1]); drawSeerr(); }).catch(e => toast(e.message, true));
  $("#oComment").onchange = e => setOpt("comment", e.target.checked);
  $("#oOpen").onchange = e => setOpt("auto_open", e.target.checked);
  $("#oResolve").onchange = e => setOpt("resolve", e.target.checked);
  $("#mDry").onclick = async () => { if (z.live) { await post("/api/seerr-live", { live: false }); toast("Dry run: nothing will be posted"); drawSeerr(); } };
  if (!z.live) arm($("#mLive"), "Confirm: go live", async () => { await post("/api/seerr-live", { live: true }); toast("Live: Media check will post to Seerr"); drawSeerr(); });
  $("#syncBtn").onclick = async e => { e.target.disabled = true; try { await post("/api/seerr-sync"); toast("Checking Seerr now"); setTimeout(drawSeerr, 2500); } catch (x) { toast(x.message, true); e.target.disabled = false; } };
  if ($("#backBtn")) arm($("#backBtn"), "Confirm: open them", async () => { await post("/api/seerr-backlog"); toast("Opening backlog issues, 10 a minute"); drawSeerr(); });
}
/* ---------- settings: appearance + shortcuts ---------- */
const THEMES = [["auto", "Auto", "M4 5h16a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-5v2h2v2H7v-2h2v-2H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1"],
  ["light", "Light", "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M11 1h2v3h-2zm0 19h2v3h-2zM1 11h3v2H1zm19 0h3v2h-3zM4.2 5.6l1.4-1.4 2.1 2.1-1.4 1.4zm12.1 12.1 1.4-1.4 2.1 2.1-1.4 1.4zM5.6 19.8l-1.4-1.4 2.1-2.1 1.4 1.4zM18.4 4.2l1.4 1.4-2.1 2.1-1.4-1.4z"],
  ["dark", "Dark", "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5"],
  ["oled", "OLED", "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2m0 3v13h8V5z"]];
const cap = s => s[0].toUpperCase() + s.slice(1);
const DAYN = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
async function drawSettings() {
  const cur = document.documentElement.dataset.pref || "auto";
  const rs = (() => { try { return localStorage.getItem("mc-refresh"); } catch { return null; } })() ?? "5";
  const z = await api("/api/settings"); if ($("#view").dataset.v !== "settings") return;
  const v = z.values, L = z.limits, sys = z.system, o = last || {};
  const row = (k, label, hint, ctl) => `<div class="frow"><div><label for="s_${k}">${label}</label><small>${hint}</small></div>${ctl}</div>`;
  const num = (k, label, hint) => row(k, label, hint, `<input id="s_${k}" data-k="${k}" type="number" inputmode="numeric" min="${L[k][0]}" max="${L[k][1]}" value="${v[k]}">`);
  const day = (k, label, hint) => row(k, label, hint, `<select id="s_${k}" data-k="${k}">${Object.entries(DAYN).map(([d, n]) => `<option value="${d}" ${v[k] === d ? "selected" : ""}>${n}</option>`).join("")}</select>`);
  const at = (k, label, hint) => row(k, label, hint, `<input id="s_${k}" data-k="${k}" type="time" value="${v[k]}">`);
  const foot = id => `<div class="dact"><button class="btn" type="button" data-save="${id}">Save</button><button class="btn" type="button" data-reset="${id}">Reset to defaults</button></div>`;
  const conn = (n, label, test) => `<div class="frow"><div><b>${label}</b><small>${z.connections[n] ? "Set up on the VM" : "Not set up"}</small></div><div class="cres"><span class="badge ${z.connections[n] ? "ok" : "mute"}" data-cs="${n}">${z.connections[n] ? "Configured" : "Not set up"}</span>${test && z.connections[n] ? `<button class="btn sm" type="button" data-test="${n}">Test</button>` : ""}</div></div>`;
  const bytesOrDash = x => x == null ? "–" : bytes(x), up = sys.uptime_s ? dur(sys.uptime_s) : "–";
  $("#view").innerHTML = `<div class="grid two">
    <div class="stack">
    <div class="card"><h2>Appearance</h2>
      <div class="seg" role="group" aria-label="Appearance">${THEMES.map(([k, l, p]) => `<button type="button" data-th="${k}" aria-pressed="${k === cur}"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill-rule="evenodd" d="${p}"/></svg>${l}</button>`).join("")}</div>
      <p class="note mt12">Saved in this browser only, so each device can look different. ${cur === "auto" ? "Auto follows your device's light or dark setting." : cur === "oled" ? "OLED uses true black, which saves power on OLED screens." : ""}</p>
      ${row("refresh", "Refresh the page every", "How often the numbers update. Also browser-only.", `<select id="s_refresh"><option value="5">5 seconds</option><option value="15">15 seconds</option><option value="30">30 seconds</option><option value="0">Paused</option></select>`)}</div>
    <div class="card" data-card="scan"><h2>Scanning</h2>
      ${num("workers", "Files read at once", "2 suits gigabit. More only helps on a faster link.")}
      ${num("tiny_mb", "Too small below (MB)", "Videos under this are flagged without being read.")}
      ${num("retry_secs", "Retry delay (seconds)", "Wait before the one retry of a failed read, so a network blip isn't called damage.")}
      ${num("slice_weeks", "Re-read everything every (weeks)", "The weekly scan re-reads 1/N of the library.")}
      ${num("deadline_h", "Weekly scan time limit (hours)", "It stops after this and carries on next time.")}
      <p class="note mt12">Takes effect the next time a scan starts.</p>${foot("scan")}</div>
    <div class="card" data-card="skip"><h2>Skipped folders</h2>
      <p class="note">One per line. Any file whose path contains the text is ignored by every scan, and forgotten from the results the next time a scan runs. Matching ignores upper and lower case.</p>
      <textarea id="s_exclude" data-k="exclude" rows="5" spellcheck="false" placeholder="Downloads&#10;Plex/TV/Old shows">${esc(v.exclude.join("\n"))}</textarea>${foot("skip")}</div>
    <div class="card" data-card="links"><h2>Links</h2>
      ${row("jellyfin_url", "Jellyfin address", "Where Open in Jellyfin goes (a search for the title). Blank hides the button.", `<input id="s_jellyfin_url" data-k="jellyfin_url" type="url" spellcheck="false" value="${esc(v.jellyfin_url)}">`)}
      ${row("seerr_url", "Seerr address", "Where Open in Seerr goes: straight to the title when Seerr knows it, otherwise a search. Blank hides the button.", `<input id="s_seerr_url" data-k="seerr_url" type="url" spellcheck="false" value="${esc(v.seerr_url)}">`)}
      ${row("sonarr_url", "Sonarr address", "Where Open in Sonarr goes, for TV shows. Blank hides the button.", `<input id="s_sonarr_url" data-k="sonarr_url" type="url" spellcheck="false" value="${esc(v.sonarr_url)}">`)}
      ${row("radarr_url", "Radarr address", "Where Open in Radarr goes, for movies. Blank hides the button.", `<input id="s_radarr_url" data-k="radarr_url" type="url" spellcheck="false" value="${esc(v.radarr_url)}">`)}
      <p class="note">These are only where the buttons point. They don't change how Media check talks to Seerr, Sonarr or Radarr.</p>${foot("links")}</div>
    <div class="card"><h2>Keyboard shortcuts</h2><dl class="keys">
      <dt><kbd>1</kbd>–<kbd>9</kbd>, <kbd>0</kbd></dt><dd>Jump between pages</dd><dt><kbd>J</kbd> <kbd>K</kbd></dt><dd>Move through problems</dd>
      <dt><kbd>Enter</kbd></dt><dd>Open the selected file</dd><dt><kbd>R</kbd></dt><dd>Re-check the selected file</dd><dt><kbd>Esc</kbd></dt><dd>Close the detail panel</dd></dl></div>
    </div>
    <div class="stack">
    <div class="card" data-card="sched"><h2>Schedule and report</h2>
      ${day("scan_day", "Weekly scan day", "")}${at("scan_time", "Weekly scan time", "VM time (Europe/London).")}
      <label class="check opt"><input type="checkbox" data-k="report_enabled" ${v.report_enabled ? "checked" : ""}> Email the report every week</label>
      <p class="note">The Send report button still works when this is off. The address is fixed in the mailer, so it can't be redirected from here.</p>
      ${day("report_day", "Report day", "")}${at("report_time", "Report time", "")}
      <p class="note mt12">Next scan: ${esc(o.next_scan || "–")}<br>Next report: ${esc(o.next_report || "–")}</p>${foot("sched")}</div>
    <div class="card" data-card="repl"><h2>Replacement safeguards</h2>
      ${num("arr_cap", "Automatic replacements a day", "Most in any 24 hours.")}
      ${num("arr_min_free_gb", "Free space needed (GB)", "No replacement onto a drive with less free space. Applies to the button too.")}
      ${num("arr_min_age_h", "Leave new files alone (hours)", "Automatic mode only: files written more recently may still be downloading.")}
      ${num("arr_brake", "Drive brake (problems a day)", "Automatic mode only: a drive with this many new problems is paused as a likely fault.")}
      <p class="note mt12">The automatic switch is on the <a href="#/replace">Replace</a> page.</p>${foot("repl")}</div>
    <div class="card"><h2>Connections</h2>
      ${conn("sonarr", "Sonarr", true)}${conn("radarr", "Radarr", true)}${conn("seerr", "Seerr", true)}${conn("mailer", "Mailer (report email)", false)}
      <p class="note">Addresses and keys live in root-only files on the VM (<span class="mono">/opt/media-check/*.env</span>), so nobody signed in here can point them somewhere else. To change one, edit the file over SSH.</p></div>
    <div class="card"><h2>Drives</h2>
      ${(o.drives || []).map(d => { const bad = (o.bad_roots || []).includes(rootPath(d.drive)); return `<div class="frow"><div><b>${esc(d.drive.toUpperCase())}:</b><small>${nf.format(d.files)} files · ${bytes(d.bytes)}</small></div><span class="badge ${bad ? "bad" : "ok"}">${bad ? "Unreachable" : "Mounted"}</span></div>`; }).join("") || '<p class="note">No data yet.</p>'}
      <p class="note">Drives are mounted read-only on the VM. Adding one means a new mount there.</p></div>
    <div class="card"><h2>System</h2>
      <p class="note"><a class="lnk" href="#/storage">Storage</a> · <a class="lnk" href="#/tasks">Open the automatic tasks →</a> · <a class="lnk" href="#/logs">Open the service logs →</a></p>
      <div class="row2"><span>Uptime</span><b>${up}</b></div><div class="row2"><span>Load</span><b class="mono">${sys.load.map(x => x.toFixed(2)).join("  ")}</b></div>
      <div class="row2"><span>Results database</span><b>${bytes(sys.db_bytes)}</b></div><div class="row2"><span>Free space on the VM</span><b>${bytesOrDash(sys.free_bytes)}</b></div>
      <div class="row2"><span>Reports kept</span><b>${sys.reports}</b></div><div class="row2"><span>Scanner updated</span><b>${clock(sys.scanner)}</b></div>
      <div class="row2"><span>ffmpeg</span><b class="mono">${esc((sys.ffmpeg || "–").replace(/ Copyright.*/, ""))}</b></div></div>
    </div></div>`;
  $("#s_refresh").value = ["0", "5", "15", "30"].includes(rs) ? rs : "5";
  $("#s_refresh").onchange = e => { try { localStorage.setItem("mc-refresh", e.target.value); } catch {} setRefresh(+e.target.value); toast(+e.target.value ? "Refreshing every " + e.target.value + " s" : "Auto-refresh paused"); };
  document.querySelectorAll("[data-th]").forEach(b => b.onclick = () => { window.setTheme(b.dataset.th); drawSettings(); });
  const field = el => el.type === "checkbox" ? el.checked : el.dataset.k === "exclude" ? el.value.split("\n") : el.type === "number" ? (el.value === "" ? "" : Number(el.value)) : el.value;
  document.querySelectorAll("[data-save]").forEach(b => b.onclick = async () => {
    const values = {}; b.closest(".card").querySelectorAll("[data-k]").forEach(el => values[el.dataset.k] = field(el));
    b.disabled = true;
    try { await post("/api/settings", { values }); toast("Saved"); refreshState(); drawSettings(); } catch (e) { toast(e.message, true); b.disabled = false; }
  });
  document.querySelectorAll("[data-reset]").forEach(b => b.onclick = () => {
    b.closest(".card").querySelectorAll("[data-k]").forEach(el => { const d = z.defaults[el.dataset.k]; if (el.type === "checkbox") el.checked = d; else el.value = Array.isArray(d) ? d.join("\n") : d; });
    toast("Defaults filled in. Press Save to keep them.");
  });
  document.querySelectorAll("[data-test]").forEach(b => b.onclick = async () => {
    const tag = document.querySelector(`[data-cs="${b.dataset.test}"]`); b.disabled = true; tag.className = "badge mute"; tag.textContent = "Testing…";
    try { const r = await post("/api/test-connection", { name: b.dataset.test }); tag.className = "badge " + (r.ok ? "ok" : "bad"); tag.textContent = r.ok ? r.detail : "Failed: " + r.detail; }
    catch (e) { tag.className = "badge bad"; tag.textContent = "Failed"; toast(e.message, true); }
    b.disabled = false;
  });
}

/* ---------- replace: delete a damaged file through Sonarr/Radarr and search again ---------- */
const RSTATE = { searching: ["Searching", "info"], downloading: ["Downloading", "info"], "no release": ["No release yet", "warn"], imported: ["Checking", "info"], verified: ["Verified", "ok"], bad: ["Damaged again", "bad"], "gave up": ["Gave up", "bad"] };
const HELD = { ready: ["Ready", "info"], new: ["Too new", "warn"], wait: ["Waiting", "warn"], timeout: ["Re-check first", "warn"], brake: ["Drive brake", "bad"], attempts: ["Needs a look", "bad"], cap: ["Daily limit", "warn"],
  absent: ["Not in Sonarr/Radarr", "mute"], unmonitored: ["Not monitored", "mute"], space: ["Low space", "bad"], notbad: ["Not damaged", "mute"], error: ["Error", "bad"], skip: ["Held back", "warn"] };
const FORCEABLE = ["ready", "new", "wait", "timeout", "brake", "attempts", "cap"];     // the Replace button can override these; the others Sonarr/Radarr or the disk rule it out
const rep = { f: "all", all: false };
const qualOf = n => (n.match(/\[(?:WEBDL|WEBRip|Bluray|HDTV|Remux)[^\]]*?-(\d{3,4}p)\]/i) || [])[1] || "";
async function drawReplace() {
  const v = $("#view"), z = await api("/api/replacements");
  if (v.dataset.v !== "replace") return;
  const pv = z.preview || [], ready = pv.filter(r => r.code === "ready"), held = pv.filter(r => r.code !== "ready");
  const open = z.log.filter(r => r.result === "replaced" && !["verified", "bad", "gave up"].includes(r.state || "searching"));
  const shown = (rep.f === "ready" ? ready : rep.f === "held" ? held : pv.slice().sort((a, b) => (a.code === "ready" ? 0 : 1) - (b.code === "ready" ? 0 : 1)));
  const reasons = {}; held.forEach(r => reasons[r.code] = (reasons[r.code] || 0) + 1);
  const rstate = r => { const [l, c] = RSTATE[r.state || "searching"] || [r.state, "mute"]; return `<span class="badge ${c}">${l}</span>`; };
  const pct = r => +((r.detail || "").match(/^(\d+)%/) || [])[1];
  const trow = r => `<tr><td><b>${esc(r.title)}</b><div class="note">${r.kind === "RADARR" ? "Radarr" : "Sonarr"} · ${r.blocklisted ? "release blocklisted · " : ""}${r.how === "auto" ? "automatic" : "button"}</div></td><td>${rstate(r)}</td>
    <td>${esc(r.detail || "")}${pct(r) >= 0 ? `<div class="rl"><svg class="sbar" viewBox="0 0 100 4" preserveAspectRatio="none"><rect class="t" width="100" height="4"/><rect class="o" width="${pct(r)}" height="4"/></svg></div>` : ""}</td><td class="nowrap">${ago(r.updated || r.at)}</td></tr>`;
  v.innerHTML = `
  <div class="grid two">
    <div class="card"><h2>Automatic replacement</h2>
      <label class="check opt"><input type="checkbox" id="aAuto" ${z.auto ? "checked" : ""} ${z.configured ? "" : "disabled"}> Replace damaged files automatically</label>
      <p class="note">${!z.configured ? "Sonarr and Radarr aren't connected yet." : z.auto ? `On: confirmed-damaged files are deleted through Sonarr or Radarr and searched for again, up to ${z.cap} a day.` : "Off: nothing is deleted unless you press Replace. The table below shows what automatic mode would do."}</p>
      <div class="row2"><span>Replaced automatically, last 24 h</span><b>${z.used} / ${z.cap}</b></div>
      <div class="row2"><span>Waiting on a download or a check</span><b>${open.length}</b></div>
      <div class="row2"><span>Last check</span><b>${z.run ? ago(z.run.at) : "–"} <small class="faint">every 10 minutes</small></b></div>
      <div class="dact"><button class="btn" id="aNow" type="button" ${z.configured ? "" : "disabled"}>Check now</button></div>
    </div>
    <div class="card"><h2>How a replacement goes</h2>
      <ol class="rules">
        <li><b>Delete:</b> Sonarr or Radarr deletes the damaged file from the drive, then searches for a new copy. A release that already came back damaged once is blocklisted first.</li>
        <li><b>Download:</b> it is followed through the download queue. If nothing turns up it searches again every 6 hours, up to 4 times, then gives up after a week.</li>
        <li><b>Check:</b> when the new file is imported, a scan reads it straight away. It only counts as replaced once it reads cleanly, and a Seerr issue gets told.</li>
        <li>Automatic mode skips new files (under ${z.min_age ?? 24} h), pauses a drive with many new problems, and stops after ${z.cap} a day. Settings has the numbers.</li>
      </ol>
    </div>
  </div>
  ${open.length ? `<div class="card flush"><h2 class="ch">In progress <span class="count2">${open.length}</span></h2><table><thead><tr><th>Title</th><th>State</th><th>Detail</th><th>Updated</th></tr></thead><tbody>${open.map(trow).join("")}</tbody></table></div>` : ""}
  <div class="card flush"><h2 class="ch">${z.auto ? "Damaged files" : "Would replace"} <span class="count2">${pv.length}</span></h2>
    <div class="fchips">
      <button class="fchip" type="button" data-rf="all" aria-pressed="${rep.f === "all"}">All ${pv.length}</button>
      <button class="fchip" type="button" data-rf="ready" aria-pressed="${rep.f === "ready"}">${z.auto ? "Next in line" : "Would replace"} ${ready.length}</button>
      <button class="fchip" type="button" data-rf="held" aria-pressed="${rep.f === "held"}">Held back ${held.length}</button>
      ${Object.entries(reasons).map(([k, n]) => `<span class="note">${n} ${(HELD[k] || HELD.skip)[0]}</span>`).join("")}
    </div>
    <table><thead><tr><th>Title</th><th>Problem</th><th>What happens</th><th class="hide-s"></th></tr></thead><tbody>
    ${(rep.all ? shown : shown.slice(0, 20)).map((r, i) => { const [hl, hc] = HELD[r.code] || HELD.skip, can = FORCEABLE.includes(r.code);
      return `<tr><td><b>${esc(r.title)}</b><div class="note mono">${[r.drive.toUpperCase() + ":", qualOf(r.path), bytes(r.size), r.kind].filter(Boolean).join(" · ")}</div></td>
      <td><span class="badge ${CLS[r.status]}">${LBL[r.status]}</span><div class="note">${esc(r.detail.slice(0, 90))}</div></td>
      <td>${r.code === "ready" ? `<ol class="steps">${r.steps.map(s => `<li>${esc(s)}</li>`).join("")}</ol>${r.attempts ? `<div class="note">${r.attempts === 1 ? "Replaced once before" : "Replaced " + r.attempts + " times before"}</div>` : ""}` : `<span class="badge ${hc}">${hl}</span><div class="note">${esc(r.action)}</div>`}</td>
      <td class="hide-s nowrap">${can ? `<button class="btn sm" type="button" data-rep="${i}">${r.code === "ready" ? "Replace" : "Replace anyway"}</button>` : ""}</td></tr>`; }).join("") || '<tr><td colspan="4" class="empty">Nothing damaged.</td></tr>'}
    </tbody></table>
    ${shown.length > 20 ? `<div class="pager"><button class="btn sm" id="repAll" type="button">${rep.all ? "Show fewer" : `Show all ${shown.length}`}</button></div>` : ""}</div>
  <div class="card flush"><h2 class="ch">History</h2><table><thead><tr><th>Title</th><th>State</th><th>Detail</th><th>When</th></tr></thead><tbody>
    ${z.log.map(r => r.result === "replaced" ? trow(r) : `<tr><td><b>${esc(r.title)}</b><div class="note">${r.how === "auto" ? "automatic" : "button"}</div></td><td><span class="badge warn">Not replaced</span></td><td class="note">${esc(r.result.replace(/^skipped: /, ""))}</td><td class="nowrap">${ago(r.at)}</td></tr>`).join("") || '<tr><td colspan="4" class="empty">Nothing replaced yet.</td></tr>'}</tbody></table></div>`;
  $("#aAuto").onchange = async e => { try { await post("/api/arr-settings", { auto: e.target.checked }); toast(e.target.checked ? "Automatic replacement on" : "Automatic replacement off"); drawReplace(); } catch (x) { toast(x.message, true); } };
  $("#aNow").onclick = async e => { e.target.disabled = true; try { await post("/api/replace-now"); toast("Checking now"); setTimeout(drawReplace, 4000); } catch (x) { toast(x.message, true); e.target.disabled = false; } };
  v.querySelectorAll("[data-rf]").forEach(b => b.onclick = () => { rep.f = b.dataset.rf; drawReplace(); });
  if ($("#repAll")) $("#repAll").onclick = () => { rep.all = !rep.all; drawReplace(); };
  v.querySelectorAll("[data-rep]").forEach(b => arm(b, "Confirm: delete + re-download", async () => {
    const r = (rep.all ? shown : shown.slice(0, 20))[+b.dataset.rep];
    await post("/api/replace", { path: r.path }); toast("Replacement requested. Sonarr/Radarr will search for a new copy."); setTimeout(drawReplace, 6000);
  }));
}
setInterval(() => { if (view === "library" && titleBusy && !document.hidden && $("#scanTitle") && !$("#view [data-armed]")) drawTitle(curTitle).catch(() => {}); }, 3000);
/* ---------- live system: CPU, memory and read speed ---------- */
let sys = null;
const mbps = v => (v >= 1e9 ? (v / 1e9).toFixed(2) + " GB/s" : v >= 1e7 ? (v / 1e6).toFixed(0) + " MB/s" : v >= 1e5 ? (v / 1e6).toFixed(1) + " MB/s" : "0 MB/s");
const gb = v => (v / 1e9).toFixed(1) + " GB";
async function loadSys() { sys = await api("/api/metrics"); paintSys(); }
setInterval(() => { if ((view === "overview" || view === "scans") && !document.hidden) loadSys().catch(() => {}); }, 5000);
/* storage widget on the Overview: used / free per drive, from /api/storage (the server caches it 30 s) */
let sto = null;
async function loadSto() { sto = await api("/api/storage"); paintSto(); }
function paintSto() {
  const c = $("#stoCard"); if (!c) return;
  if (!sto) { c.innerHTML = '<h2>Storage</h2><div class="skel w2"></div>'; return; }
  const pct = (u, t) => t ? Math.round(u / t * 100) : 0, low = sto.drives.filter(d => d.ok && d.low).length;
  c.innerHTML = `<h2><span>Storage ${low ? `<span class="badge warn">${low} low on space</span>` : ""}</span><a class="lnk r" href="#/storage">Details →</a></h2>
    <div class="row2"><span>All drives</span><b>${bytes(sto.free)} free · ${bytes(sto.used)} of ${bytes(sto.total)} used (${pct(sto.used, sto.total)}%)</b></div>${ubar(sto.used, sto.total)}
    <div class="stgrid">${sto.drives.map(d => d.ok ? `<div class="sti"><div class="row2"><b class="mono">${esc(d.drive.toUpperCase())}:</b><span class="${d.low ? "neg" : "note"}">${bytes(d.free)} free</span></div>${ubar(d.used, d.total)}<small class="note">${bytes(d.used)} of ${bytes(d.total)} · ${pct(d.used, d.total)}%</small></div>`
      : `<div class="sti"><div class="row2"><b class="mono">${esc(d.drive.toUpperCase())}:</b><span class="neg">unreachable</span></div></div>`).join("")}</div>`;
}
setInterval(() => { if (view === "overview" && !document.hidden) loadSto().catch(() => {}); }, 30000);
function liveChart(el, h, key, max0) {
  const vals = h.map(p => p[key]); if (vals.length < 2) { el.textContent = ""; return; }
  const w = Math.max(el.clientWidth, 120), ht = 64, T = 4, B = 4, max = max0 || nice(Math.max(...vals, 2e7)), t0 = h[0].t, span = Math.max(h[h.length - 1].t - t0, 1);
  const xs = h.map(p => 1 + (p.t - t0) / span * (w - 2)), y = v => T + (ht - T - B) * (1 - Math.min(v, max) / max), ys = vals.map(y), line = curve(xs, ys), n = vals.length - 1;
  const fmt = v => key === "net" ? mbps(v) : v.toFixed(0) + "%", tm = t => new Date(t * 1000).toLocaleTimeString("en-GB");
  el.innerHTML = `<svg viewBox="0 0 ${w} ${ht}" width="${w}" height="${ht}" role="img" aria-label="${key} over the last hour, now ${fmt(vals[n])}"><line class="gl" x1="0" x2="${w}" y1="${y(max / 2).toFixed(1)}" y2="${y(max / 2).toFixed(1)}"/>
    <path class="ar" d="${line}L${xs[n].toFixed(1)} ${ht - B}L${xs[0].toFixed(1)} ${ht - B}Z"/><path class="ln" d="${line}"/><circle class="mk" cx="${xs[n].toFixed(1)}" cy="${ys[n].toFixed(1)}" r="3"/>
    <g class="tip"><line class="tl" y1="${T}" y2="${ht - B}"/><text class="tt" y="12"></text></g><rect class="hit" width="${w}" height="${ht}"/></svg>`;
  const svg = el.firstChild, tip = $(".tip", svg), tl = $(".tl", tip), tt = $(".tt", tip);
  const at = e => { const x = e.clientX - svg.getBoundingClientRect().left, i = xs.reduce((b, v, j) => Math.abs(v - x) < Math.abs(xs[b] - x) ? j : b, 0);
    tl.setAttribute("x1", xs[i]); tl.setAttribute("x2", xs[i]); tt.textContent = `${fmt(vals[i])} · ${tm(h[i].t)}`; tt.setAttribute("x", xs[i] > w * .6 ? xs[i] - 6 : xs[i] + 6); tt.setAttribute("text-anchor", xs[i] > w * .6 ? "end" : "start"); tip.classList.add("on"); };
  const hit = $(".hit", svg); hit.addEventListener("pointermove", at); hit.addEventListener("pointerdown", at); hit.addEventListener("pointerleave", () => tip.classList.remove("on"));
}
let OV = null;
// The Read speed tile: the live network rate while anything is being read (full, targeted or scheduled scan), else idle.
function paintRead() {
  const big = $("#rdBig"), sub = $("#rdSub"), o = OV;
  if (!big || !o) return;
  const live = sys?.now?.net || 0, busy = live > 1e6 || o.running.length > 0 || o.targeted_running;
  big.textContent = live > 1e6 ? mbps(live) : busy ? "starting…" : "idle";
  sub.textContent = o.eta_s && o.running.length ? "ETA " + dur(o.eta_s) : busy ? (o.targeted_running && !o.running.length ? "folder scan" : "reading now") : "—";
}
function paintSys() {
  paintRead();
  const card = $("#sysCard"), line = $("#sysLine"), n = sys?.now;
  if (!n) { if (card) card.innerHTML = '<h2>System</h2><p class="note">Collecting the first readings…</p>'; if (line) line.textContent = ""; return; }
  const per = Object.entries(n.drives).filter(([, v]) => v > 1e5).sort((a, b) => b[1] - a[1]).map(([d, v]) => `${d.toUpperCase()}: ${mbps(v)}`).join(" · ");
  if (line) line.textContent = `Reading ${mbps(n.net)}${per ? " (" + per + ")" : ""} · CPU ${n.cpu.toFixed(0)}% · memory ${n.mem.toFixed(0)}%`;
  if (!card || card.matches(":hover")) return;                      // leave a chart alone while it is being read
  const col = (c, label, big, sub, key, max) => `<div class="sysc"><span class="syl">${label}</span><b class="syv">${big}</b><small>${sub}</small><div class="live ${c}" data-key="${key}" data-max="${max}"></div></div>`;
  card.innerHTML = `<h2>System <span class="note">live, last hour</span></h2><div class="sysgrid">
    ${col("c1", "CPU", n.cpu.toFixed(0) + "%", `${n.wait.toFixed(0)}% waiting on the disk or network`, "cpu", 100)}
    ${col("c2", "Memory", n.mem.toFixed(0) + "%", `${gb(n.mem_used)} of ${gb(n.mem_total)} used`, "mem", 100)}
    ${col("c3", "Read speed", mbps(n.net), per || "no files being read", "net", 0)}</div>`;
  card.querySelectorAll(".live").forEach(el => liveChart(el, sys.history, el.dataset.key, +el.dataset.max));
}
/* ---------- tasks: the automatic jobs (like Sonarr/Radarr System > Tasks) and storage per drive ---------- */
const day = t => new Date(t * 1000).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const when = (t, now) => { const d = t - now; return d <= 5 ? "any moment" : d < 90 ? "in " + Math.round(d) + "s" : d < 5400 ? "in " + Math.round(d / 60) + " min" : d < 129600 ? "in " + Math.round(d / 3600) + " h" : day(t); };
const took = (a, b) => !a || !b ? "" : b - a < 90 ? Math.max(Math.round(b - a), 1) + "s" : dur(b - a);
const ubar = (used, total) => { const p = total ? Math.min(used / total * 100, 100) : 0; return `<svg class="sbar" viewBox="0 0 100 6" preserveAspectRatio="none" role="img" aria-label="${p.toFixed(0)}% used"><rect class="${p >= 97 ? "b" : p >= 90 ? "w" : "o"}" x="0" width="${p}" height="6"/></svg>`; };
let tkKey = "";
async function drawTasks() {
  const v = $("#view"), j = await api("/api/jobs");
  if (v.dataset.v !== "tasks" || v.querySelector("[data-armed]")) return;
  const key = JSON.stringify(j.jobs) + Math.floor(j.now / 30);       // repaint on a change, and every 30 s so "in 3 min" stays true
  if (key === tkKey && $("#tkJobs")) return;
  tkKey = key;
  const jobRow = t => `<tr><td><b>${esc(t.name)}</b><small class="note">${esc(t.desc)}</small></td><td class="mono nw hide-s">${esc(t.every)}</td>
    <td>${t.last ? `<span class="nw"><span class="badge ${t.last.ok ? "ok" : "bad"}">${t.last.ok ? "OK" : "Failed"}</span> <span class="mono">${ago(t.last.end)}</span>${took(t.last.start, t.last.end) ? ` <span class="note">· took ${took(t.last.start, t.last.end)}</span>` : ""}</span>${t.last.detail ? `<small class="note">${esc(t.last.detail)}</small>` : ""}` : '<span class="note">Not recorded yet</span>'}</td>
    <td class="mono nw">${t.running ? '<span class="badge info">Running</span>' : t.next ? esc(when(t.next, j.now)) : "–"}</td>
    <td class="act"><button class="btn sm" type="button" data-run="${t.id}" ${t.running ? "disabled" : ""}>${t.running ? "Running…" : "Run now"}</button></td></tr>`;
  v.innerHTML = `<div class="card flush" id="tkJobs"><h2 class="pad">Scheduled tasks</h2><table class="tasks"><thead><tr><th>Task</th><th class="hide-s">Interval</th><th>Last run</th><th>Next run</th><th></th></tr></thead><tbody>${j.jobs.map(jobRow).join("")}</tbody></table></div>`;
  v.querySelectorAll("[data-run]").forEach(b => {
    const t = j.jobs.find(x => x.id === b.dataset.run), go = async () => { try { await post("/api/jobs/run", { id: t.id }); toast("Started: " + t.name); setTimeout(() => { tkKey = ""; drawTasks().catch(() => {}); }, 1500); } catch (e) { toast(e.message, true); } };
    t.emails ? arm(b, "Confirm: email it", go) : b.onclick = go;
  });
}
setInterval(() => { if (view === "tasks" && !document.hidden) drawTasks().catch(() => {}); }, 5000);

/* ---------- storage: used / free / total per drive ---------- */
let stKey = "";
async function drawStorage() {
  const v = $("#view"), s = await api("/api/storage");
  if (v.dataset.v !== "storage") return;
  const key = JSON.stringify(s);
  if (key === stKey && $("#stPage")) return;
  stKey = key;
  const pct = (u, t) => t ? Math.round(u / t * 100) : 0;
  const drive = d => d.ok ? `<tr><td class="mono"><b>${esc(d.drive.toUpperCase())}:</b></td><td class="barc">${ubar(d.used, d.total)}</td><td class="num">${bytes(d.used)} <small>${pct(d.used, d.total)}%</small></td>
      <td class="num ${d.low ? "neg" : ""}">${bytes(d.free)}${d.low ? ' <span class="badge warn" title="Below the free space a replacement needs">Low</span>' : ""}</td><td class="num hide-s">${bytes(d.total)}</td><td class="num hide-s">${bytes(d.video_bytes)}</td></tr>`
    : `<tr><td class="mono"><b>${esc(d.drive.toUpperCase())}:</b></td><td colspan="5" class="neg">Couldn't read this drive just now</td></tr>`;
  v.innerHTML = `<div id="stPage"><div class="grid kpis k4">
      <div class="card kpi"><span>Total</span><b>${bytes(s.total)}</b><small>${s.drives.filter(d => d.ok).length} drives</small></div>
      <div class="card kpi"><span>Used</span><b>${bytes(s.used)}</b><small>${pct(s.used, s.total)}% of the total</small></div>
      <div class="card kpi ${s.free < s.total * 0.02 ? "bad" : ""}"><span>Free</span><b>${bytes(s.free)}</b><small>${pct(s.free, s.total)}% of the total</small></div>
      <div class="card kpi"><span>Video</span><b>${bytes(s.video_bytes)}</b><small>the scanner knows about</small></div></div>
    <div class="card"><h2>Drives</h2>${ubar(s.used, s.total)}
      <table class="stor"><thead><tr><th>Drive</th><th></th><th class="num">Used</th><th class="num">Free</th><th class="num hide-s">Total</th><th class="num hide-s">Video</th></tr></thead><tbody>${s.drives.map(drive).join("")}</tbody></table>
      <p class="note mt12">Read straight from the drives, refreshed every 30 seconds. "Video" is the video the scanner knows about on that drive. A drive is flagged Low under ${Math.round(s.min_free / 1e9)} GB free (what a replacement needs) or under 2%.</p></div></div>`;
}
setInterval(() => { if (view === "storage" && !document.hidden) drawStorage().catch(() => {}); }, 30000);

/* ---------- logs ---------- */
const lg = { src: "", lvl: "", q: "" };
async function drawLogs() {
  const v = $("#view");
  if (!$("#lgBody")) {
    v.innerHTML = `<div class="card"><div class="fchips lgbar" role="group" aria-label="Log filters">
      ${["", "Dashboard", "Scans", "Seerr", "Replace", "Reports", "Schedules", "Settings"].map(s => `<button class="fchip" type="button" data-lsrc="${s}" aria-pressed="${lg.src === s}">${s || "All"}</button>`).join("")}
      <span class="sp"></span><button class="fchip" type="button" id="lgWarn" aria-pressed="${lg.lvl === "warn"}">Problems and errors only</button>
      <input type="search" id="lgQ" placeholder="Search the log" aria-label="Search the log" value="${esc(lg.q)}">
      <label class="check opt"><input type="checkbox" id="lgLive" checked> Live</label></div><p class="note" id="lgMeta"> </p></div>
      <div class="card flush"><table class="logt"><tbody id="lgBody"></tbody></table></div>`;
    v.querySelectorAll("[data-lsrc]").forEach(b => b.onclick = () => { lg.src = b.dataset.lsrc; v.querySelectorAll("[data-lsrc]").forEach(x => x.setAttribute("aria-pressed", x === b)); drawLogs().catch(e => toast(e.message, true)); });
    $("#lgWarn").onclick = e => { lg.lvl = lg.lvl ? "" : "warn"; e.currentTarget.setAttribute("aria-pressed", !!lg.lvl); drawLogs().catch(x => toast(x.message, true)); };
    let tm; $("#lgQ").oninput = e => { clearTimeout(tm); tm = setTimeout(() => { lg.q = e.target.value; drawLogs().catch(x => toast(x.message, true)); }, 300); };
  }
  const d = await api("/api/logs?" + new URLSearchParams(lg));
  if (v.dataset.v !== "logs" || !$("#lgBody")) return;
  const tf = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  $("#lgMeta").textContent = d.window ? `${nf.format(d.rows.length)} of ${nf.format(d.matched)} matching lines, newest first. The journal window holds the last ${nf.format(d.window)} lines, back to ${tf.format(d.oldest * 1000)}.` : "The journal has no lines for these services yet.";
  $("#lgBody").innerHTML = d.rows.map(r => `<tr class="lg ${r.level}"><td class="mono nowrap">${tf.format(r.t * 1000)}</td><td><span class="badge mute">${esc(r.src)}</span></td><td class="mono msg">${esc(r.msg)}</td></tr>`).join("") || '<tr><td colspan="3" class="empty">No lines match.</td></tr>';
}
setInterval(() => { if (view === "logs" && $("#lgLive")?.checked && !document.hidden && !getSelection().toString() && document.activeElement !== $("#lgQ")) drawLogs().catch(() => {}); }, 4000);
setInterval(() => { if (view === "replace" && !document.hidden && !document.activeElement.closest?.("#view input,#view select")) drawReplace().catch(() => {}); }, 15000);
setInterval(() => { if (view === "seerr" && !document.hidden && !document.activeElement.closest?.("#view input,#view select")) drawSeerr().catch(() => {}); }, 15000);


/* ---------- library: every title, with how much of it has been verified ---------- */
const lib = { q: "", f: "all", sort: "name", shown: 60, rows: null };
const kindLbl = { tv: "TV", movie: "Movie", other: "Other" };
const yearOf = p => (p.match(/\((\d{4})\)/) || [])[1] || "";
async function drawLibrary() {
  const v = $("#view");
  if (!lib.rows) lib.rows = await api("/api/titles");
  if (v.dataset.v !== "library" || location.hash.split("/")[2]) return;
  let rows = lib.rows.filter(t => (lib.f === "all" || (lib.f === "problems" ? t.problems : lib.f === "unread" ? t.pending : lib.f === "verified" ? t.ok === t.files : t.kind === lib.f)) && (!lib.q || tname(t.path).toLowerCase().includes(lib.q.toLowerCase())));
  const by = { name: (a, b) => tname(a.path).localeCompare(tname(b.path)), problems: (a, b) => b.problems - a.problems || tname(a.path).localeCompare(tname(b.path)), size: (a, b) => b.bytes - a.bytes, progress: (a, b) => a.ok / a.files - b.ok / b.files };
  rows = rows.slice().sort(by[lib.sort]);
  const chips = [["all", "All"], ["tv", "TV"], ["movie", "Movies"], ["problems", "Problems"], ["unread", "Unread"], ["verified", "Verified"]];
  v.innerHTML = `
  <div class="tools">
    ${chips.map(([k, l]) => `<button class="fchip" data-f="${k}" aria-pressed="${lib.f === k}">${l}</button>`).join("")}
    <select id="lsort" aria-label="Sort">${[["name", "Name"], ["problems", "Most problems"], ["size", "Largest"], ["progress", "Least verified"]].map(([k, l]) => `<option value="${k}" ${lib.sort === k ? "selected" : ""}>${l}</option>`).join("")}</select>
    <input id="lq" type="search" placeholder="Search titles" value="${esc(lib.q)}" aria-label="Search titles">
    <span class="note ml-auto">${nf.format(rows.length)} of ${nf.format(lib.rows.length)} titles</span>
  </div>
  <div class="cards">${rows.slice(0, lib.shown).map((t, i) => `<button class="tcard" type="button" data-i="${i}">
      <span class="tn" title="${esc(tname(t.path))}">${esc(tname(t.path))}</span>
      <span class="tm"><span class="badge mute">${kindLbl[t.kind]}</span>${yearOf(t.path) ? `<span>${yearOf(t.path)}</span>` : ""}<span class="mono">${esc(drive(t.path))}:</span>${t.problems ? `<span class="badge bad">${t.problems} ${t.problems === 1 ? "problem" : "problems"}</span>` : t.pending ? `<span class="badge info">${t.pending} unread</span>` : '<span class="badge ok">Verified</span>'}</span>
      ${sbar(t.ok, t.pending, t.problems, t.files)}
      <span class="ts"><span>${nf.format(t.ok)} / ${nf.format(t.files)} ${t.files === 1 ? "file" : "files"}</span><span class="mono">${bytes(t.bytes)}</span></span></button>`).join("") || '<p class="empty">No titles match.</p>'}</div>
  ${rows.length > lib.shown ? '<div class="pager"><button class="btn" id="more" type="button">Show more</button></div>' : ""}`;
  const go = t => location.hash = "#/library/" + encodeURIComponent(t.path);
  v.querySelectorAll(".tcard").forEach(c => c.onclick = () => go(rows[+c.dataset.i]));
  v.querySelectorAll("[data-f]").forEach(b => b.onclick = () => { lib.f = b.dataset.f; lib.shown = 60; drawLibrary(); });
  $("#lsort").onchange = e => { lib.sort = e.target.value; drawLibrary(); };
  let qt; $("#lq").oninput = e => { clearTimeout(qt); qt = setTimeout(() => { lib.q = e.target.value; lib.shown = 60; drawLibrary().then(() => { const i = $("#lq"); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }); }, 250); };
  if ($("#more")) $("#more").onclick = () => { lib.shown += 60; drawLibrary(); };
}
let curTitle = "", titleBusy = false, titleGrace = 0, wasScanning = false;
async function drawTitle(path) {
  const v = $("#view"); curTitle = path;
  const [files, sc] = await Promise.all([api("/api/title?" + new URLSearchParams({ path })), api("/api/scans")]);
  if (v.dataset.v !== "library" || curTitle !== path) return;
  const overlap = (a, b) => (a + "/").startsWith(b + "/") || (b + "/").startsWith(a + "/");     // the scan is of this title, a folder inside it, or a drive/folder containing it
  const t = sc.targeted, trun = sc.targeted_running && t?.state === "running" && !t.refresh && overlap(path, t.path || "");
  const reading = new Map(sc.reading.filter(r => r.path.startsWith(path + "/")).map(r => [r.path, r.frac]));
  const qpos = sc.queue.findIndex(q => !q.refresh && overlap(path, q.path));
  const scanning = trun || reading.size > 0, queued = !scanning && qpos >= 0;
  titleBusy = scanning || queued || Date.now() < titleGrace;
  if (wasScanning && !titleBusy && t?.state === "done" && !t.refresh) toast(`Scan finished: ${nf.format(t.done)} files read, ${t.problems ? t.problems + (t.problems === 1 ? " problem" : " problems") : "no problems"}`, !!t.problems);
  wasScanning = scanning || queued;
  const kept = [...v.querySelectorAll("details.season")].map(d => d.open);            // keep seasons open/closed across live refreshes
  const tb = t?.total_bytes || 0, eff = Math.min(tb, (t?.done_bytes || 0) + sc.inflight_bytes), now = Date.now() / 1000;
  const eta = trun && eff > 0 && now > t.started ? (now - t.started) * (tb - eff) / eff : null;
  const wider = trun && t.path !== path;                                   // a drive or folder scan that happens to cover this title
  const banner = trun ? `<div class="card scanbox"><div class="row2"><span><i class="dot run"></i> <b>Scanning</b>${wider ? ` <span class="note">as part of ${esc(shortPath(t.path))}</span>` : ""}</span><b>${tb ? (eff / tb * 100).toFixed(1) : 0}% · ${nf.format(t.done)} / ${nf.format(t.total)} files</b></div>
      ${sbar(eff, tb - eff, 0, tb)}<div class="row2"><span class="note">${bytes(eff)} of ${bytes(tb)}</span><span class="note">${eta ? dur(eta) + " left" : "estimating"}</span></div></div>`
    : scanning ? `<div class="card scanbox"><div class="row2"><span><i class="dot run"></i> <b>Being read now</b> <span class="note">by the full scan</span></span><span class="note">${reading.size} ${reading.size === 1 ? "file" : "files"} in progress</span></div></div>`
    : queued ? `<div class="card scanbox"><div class="row2"><span><i class="dot info"></i> <b>Queued</b> <span class="note">waiting for the current scan to finish</span></span><span class="note">${qpos + 1} of ${sc.queue.length} in the queue</span></div></div>`
    : titleBusy ? `<div class="card scanbox"><div class="row2"><span><i class="dot run"></i> <b>Starting</b> <span class="note">the scan is about to begin</span></span></div></div>` : "";
  const cell = f => reading.has(f.path) ? `<span class="badge info live">Reading ${Math.round(reading.get(f.path) * 100)}%</span>`
    : (trun || queued) && f.status === "PENDING" ? '<span class="badge mute">Queued</span>' : status(f.status) + sevBadge(f);
  const tot = { ok: 0, pending: 0, bad: 0 };
  files.forEach(f => f.status === "OK" ? tot.ok++ : f.status === "PENDING" ? tot.pending++ : tot.bad++);
  const seasons = new Map();
  for (const f of files) { const m = f.path.split("/").pop().match(/S(\d+)E(\d+)/i), k = m ? +m[1] : -1; (seasons.get(k) || seasons.set(k, []).get(k)).push({ ...f, ep: m ? +m[2] : 0 }); }
  const qual = n => (n.match(/\[(?:WEBDL|WEBRip|Bluray|HDTV|Remux)[^\]]*?-(\d{3,4}p)\]/i) || [])[1] || "";
  const row = f => `<tr><td class="mono">${f.ep ? "E" + String(f.ep).padStart(2, "0") : ""}</td><td>${fileCell(f.path)}</td><td class="hide-s">${qual(f.path) ? `<span class="badge mute">${qual(f.path)}</span>` : ""}</td><td class="num hide-s">${bytes(f.size)}</td><td class="num hide-s">${f.duration ? dur(f.duration) : "–"}</td><td>${cell(f)}</td><td class="nowrap hide-s">${f.checked ? ago(f.checked) : "–"}</td><td class="hide-s"><button class="btn sm" data-re="${esc(f.path)}" type="button">Re-check</button></td></tr>`;
  const table = list => `<div class="card flush"><table><thead><tr><th>#</th><th>File</th><th class="hide-s">Quality</th><th class="num hide-s">Size</th><th class="num hide-s">Length</th><th>Status</th><th class="hide-s">Checked</th><th class="hide-s"></th></tr></thead><tbody>${list.map(row).join("")}</tbody></table></div>`;
  const keys = [...seasons.keys()].sort((a, b) => a - b), tv = keys.length > 1 || (keys[0] ?? -1) >= 0;
  const lk = await mediaButtons(path); if (v.dataset.v !== "library") return;
  v.innerHTML = `
  <a class="lnk back" href="#/library">← Library</a>
  <div class="thead"><div><h2>${esc(tname(path))}</h2>
    <div class="tm"><span class="badge mute">${esc(drive(path))}:</span>${tot.bad ? `<span class="badge bad">${tot.bad} ${tot.bad === 1 ? "problem" : "problems"}</span>` : ""}${tot.pending ? `<span class="badge info">${tot.pending} unread</span>` : ""}${tot.ok ? `<span class="badge ok">${tot.ok} verified</span>` : ""}<span class="note">${nf.format(files.length)} files · ${bytes(files.reduce((a, f) => a + (f.size || 0), 0))}</span></div>
    <p class="note mono">${esc(rel(path))}</p></div>
    <span class="tlinks ml-auto">${lk}<button class="btn" id="scanTitle" type="button" ${scanning || queued ? "disabled" : ""}>${scanning ? "Scanning…" : queued ? "Queued" : "Scan this title"}</button></span></div>
  ${banner}
  ${tv ? keys.map(k => { const l = seasons.get(k), c = { ok: l.filter(f => f.status === "OK").length, pending: l.filter(f => f.status === "PENDING").length }; c.bad = l.length - c.ok - c.pending;
    return `<details class="season" ${keys.length === 1 || c.bad ? "open" : ""}><summary><span>${k < 0 ? "Other files" : k === 0 ? "Specials" : "Season " + k}</span>${c.bad ? `<span class="badge bad">${c.bad} ${c.bad === 1 ? "problem" : "problems"}</span>` : ""}<span class="note">${c.ok} / ${l.length}</span>${sbar(c.ok, c.pending, c.bad, l.length)}</summary>${table(l.sort((a, b) => a.ep - b.ep))}</details>`; }).join("") : table(files)}`;
  v.querySelectorAll("details.season").forEach((d, i) => { if (kept[i] !== undefined) d.open = kept[i]; });
  arm($("#scanTitle"), "Confirm scan", async () => { await post("/api/scan-path", { path, force: true }); toast("Scan queued: " + tname(path)); titleGrace = Date.now() + 20000; titleBusy = true; setTimeout(() => drawTitle(path).catch(() => {}), 1000); });
  v.querySelectorAll("[data-re]").forEach(b => b.onclick = async () => { try { await post("/api/recheck", { path: b.dataset.re }); toast("Re-check started"); titleGrace = Date.now() + 20000; titleBusy = true; setTimeout(() => drawTitle(path).catch(() => {}), 1000); } catch (e) { toast(e.message, true); } });
}


/* ---------- System: Health, About, Events, Backup, Updates ---------- */
const lvlBadge = { ok: ["ok", "OK"], info: ["info", "Note"], warn: ["warn", "Warning"], error: ["bad", "Error"] };
const stamp = t => t ? new Date(t * 1000).toLocaleString("en-GB", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "–";
const dl = rows => `<dl class="dl wide">${rows.filter(r => r[1] != null && r[1] !== "").map(r => `<dt>${esc(r[0])}</dt><dd>${r[2] ? r[1] : esc(r[1])}</dd>`).join("")}</dl>`;
let hlKey = "";
async function drawHealth() {
  const v = $("#view"), [h, a] = await Promise.all([api("/api/health"), api("/api/about")]);
  if (v.dataset.v !== "health") return;
  const key = JSON.stringify([h, a.vm_uptime && 0, a.db_bytes]);
  if (key === hlKey && $("#hlPage")) return;
  hlKey = key;
  const bad = h.checks.filter(c => c.level === "error").length, warn = h.checks.filter(c => c.level === "warn").length;
  const row = c => `<tr><td class="nowrap"><span class="badge ${lvlBadge[c.level][0]}">${lvlBadge[c.level][1]}</span></td><td><b>${esc(c.title)}</b>${c.detail ? `<br><small class="muted">${esc(c.detail)}</small>` : ""}</td><td class="num">${c.link ? `<a class="btn sm" href="${esc(c.link)}">Open</a>` : ""}</td></tr>`;
  v.innerHTML = `<div id="hlPage"><div class="card"><h2>Health <span class="badge ${bad ? "bad" : warn ? "warn" : "ok"}">${bad ? bad + " error" + (bad > 1 ? "s" : "") : warn ? warn + " warning" + (warn > 1 ? "s" : "") : "All good"}</span>
        <button class="btn sm r" type="button" id="hlRe">Check now</button></h2>
      <table class="stor"><tbody>${h.checks.map(row).join("")}</tbody></table>
      <p class="note mt12">Checked ${ago(h.t)}, then again every minute. The connection checks to Sonarr, Radarr and Seerr repeat every 5 minutes.</p></div>
    <div class="grid two"><div class="card"><h2>About</h2>${dl([["Version", `<b class="mono">v${esc(a.version)}</b> <small class="muted mono">build ${esc(a.build)}</small>`, 1], ["Deployed", stamp(a.deployed)], ["Dashboard started", stamp(a.started) + " (" + ago(a.started) + ")"],
        ["Runs jobs with", a.runner === "systemd" ? "systemd" : "the dashboard itself"], ["Sign-in", { cloudflare: "Cloudflare Access", password: "Password", proxy: "Reverse proxy", none: "None (open)" }[a.auth] || a.auth], ["Operating system", a.os], ["Kernel", a.kernel], ["Python", a.python], ["ffmpeg", a.ffmpeg], ["Host", a.host + " · " + a.tz], ["Uptime", a.vm_uptime ? dur(a.vm_uptime) : ""], ["Free disk", a.free_bytes != null ? bytes(a.free_bytes) : ""]])}</div>
    <div class="card"><h2>More info</h2>${dl([["Install folder", `<code>${esc(a.install)}</code>`, 1], ["Library folders", a.roots.map(r => `<code>${esc(r.label)}</code> → <code>${esc(r.path)}</code>`).join("<br>"), 1], ["State folder", `<code>${esc(a.state)}</code>`, 1], ["Database", `<code>${esc(a.db)}</code> <small class="muted">${bytes(a.db_bytes)}</small>`, 1], ["Backups", `<code>${esc(a.backups)}</code>`, 1]])}
      <div class="tools">${a.links.map(l => `<a class="btn sm" href="${esc(l.url)}" target="_blank" rel="noopener noreferrer">${esc(l.name)} ↗</a>`).join("")}${a.auth === "password" ? `<button class="btn sm" id="signOut" type="button">Sign out</button>` : ""}</div>
      <p class="note mt12">Keys 1 to 9 and 0 jump between the first ten pages. Settings, Backup and the rest of the System pages are in the sidebar.</p></div></div></div>`;
  if ($("#signOut")) $("#signOut").onclick = async () => { try { await post("/api/logout"); } finally { location.href = "/login"; } };
  $("#hlRe").onclick = async e => { e.currentTarget.disabled = true; try { await post("/api/health-refresh"); hlKey = ""; await drawHealth(); } catch (x) { toast(x.message, true); } };
}
async function healthDot() {
  const h = await api("/api/health"), bad = h.checks.some(c => c.level === "error"), warn = h.checks.some(c => c.level === "warn");
  $("#dotHealth").className = "ndot " + (bad ? "bad" : warn ? "warn" : "ok");
  $("#dotHealth").parentNode.title = "Health" + (bad ? ": errors" : warn ? ": warnings" : ": all good");
}
healthDot().catch(() => {}); setInterval(() => { if (!document.hidden) healthDot().catch(() => {}); }, 60000);
setInterval(() => { if (view === "health" && !document.hidden) drawHealth().catch(() => {}); }, 30000);
api("/api/about").then(a => { $("#ver").textContent = "v" + a.version; $("#ver").title = "Build " + a.build + ", deployed " + stamp(a.deployed); }).catch(() => {});

const ev = { lvl: "", src: "", q: "" };
async function drawEvents() {
  const v = $("#view");
  const d = await api("/api/events?" + new URLSearchParams(ev));
  if (v.dataset.v !== "events") return;
  if (!$("#evBody")) {
    v.innerHTML = `<div class="card"><div class="fchips lgbar" role="group" aria-label="Event filters"><span id="evSrc"></span><span class="sp"></span>
      <button class="fchip" type="button" id="evWarn" aria-pressed="${ev.lvl === "warn"}">Warnings and errors only</button>
      <input type="search" id="evQ" placeholder="Search events" aria-label="Search events" value="${esc(ev.q)}"></div><p class="note" id="evMeta"> </p></div>
      <div class="card flush"><table class="logt"><tbody id="evBody"></tbody></table></div>`;
    $("#evWarn").onclick = e => { ev.lvl = ev.lvl ? "" : "warn"; e.currentTarget.setAttribute("aria-pressed", !!ev.lvl); drawEvents().catch(x => toast(x.message, true)); };
    let tm; $("#evQ").oninput = e => { clearTimeout(tm); tm = setTimeout(() => { ev.q = e.target.value; drawEvents().catch(x => toast(x.message, true)); }, 300); };
  }
  $("#evSrc").innerHTML = ["", ...d.sources].map(s => `<button class="fchip" type="button" data-esrc="${esc(s)}" aria-pressed="${ev.src === s}">${s ? esc(s[0].toUpperCase() + s.slice(1)) : "All"}</button>`).join("");
  $("#evSrc").querySelectorAll("[data-esrc]").forEach(b => b.onclick = () => { ev.src = b.dataset.esrc; drawEvents().catch(x => toast(x.message, true)); });
  $("#evMeta").textContent = `${nf.format(d.rows.length)} of ${nf.format(d.total)} events, newest first. Scans, replacements, Seerr activity, failed tasks and every button press are kept for 90 days.`;
  const tf = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  $("#evBody").innerHTML = d.rows.map(r => `<tr class="lg ${r.level === "warn" ? "warn" : r.level === "error" ? "error" : ""}"><td class="mono nowrap">${tf.format(r.ts * 1000)}</td><td><span class="badge mute">${esc(r.source)}</span></td><td class="msg">${esc(r.message)}</td><td class="mono nowrap hide-s">${esc(r.who || "")}</td></tr>`).join("") || '<tr><td class="note">Nothing yet.</td></tr>';
}
setInterval(() => { if (view === "events" && !document.hidden && !getSelection().toString() && document.activeElement !== $("#evQ")) drawEvents().catch(() => {}); }, 10000);

let bkKey = "";
async function drawBackup() {
  const v = $("#view"), d = await api("/api/backups");
  if (v.dataset.v !== "backup") return;
  const key = JSON.stringify(d);
  if (key === bkKey && $("#bkPage")) return;
  bkKey = key;
  const kind = { auto: "Daily", manual: "Manual", "pre-restore": "Before a restore" };
  const row = b => `<tr><td class="mono">${esc(b.name)}</td><td><span class="badge mute">${kind[b.kind]}</span></td><td class="num">${bytes(b.size)}</td><td>${stamp(b.mtime)} <small class="muted">${ago(b.mtime)}</small></td>
    <td class="num nowrap"><a class="btn sm" href="/api/backup-download?name=${encodeURIComponent(b.name)}" download>Download</a> <button class="btn sm" type="button" data-rs="${esc(b.name)}">Restore</button> <button class="btn sm" type="button" data-rm="${esc(b.name)}">Delete</button></td></tr>`;
  v.innerHTML = `<div id="bkPage"><div class="card"><h2>Backup <button class="btn sm r" type="button" id="bkNew">Back up now</button></h2>
      <p class="note">A copy of the scan database (results, settings, schedules, history) is taken every day at 03:30 and the newest ${d.keep} are kept. ${d.last ? `The last run ${d.last.ok ? "made" : "failed:"} ${esc(d.last.detail || "")} ${ago(d.last.end)}.` : ""} ${d.next ? "Next backup " + day(d.next) + "." : ""}
      The Sonarr, Radarr and Seerr keys aren't in it, because they live in root-only files on the VM.</p></div>
    <div class="card flush"><table class="stor"><thead><tr><th>Backup</th><th>Type</th><th class="num">Size</th><th>Taken</th><th></th></tr></thead><tbody>${d.backups.map(row).join("") || '<tr><td colspan="5" class="note">No backups yet. Press Back up now.</td></tr>'}</tbody></table></div>
    <p class="note">Restoring replaces the current scan results, settings and history with the backup's. A safety copy of what's there now is taken first, and it shows in this list as "Before a restore". It won't run while a scan, sync or replacement is in progress.</p></div>`;
  $("#bkNew").onclick = async e => { e.currentTarget.disabled = true; try { await post("/api/backup-create"); toast("Backup made"); bkKey = ""; await drawBackup(); } catch (x) { toast(x.message, true); e.currentTarget.disabled = false; } };
  v.querySelectorAll("[data-rs]").forEach(b => arm(b, "Restore", async () => { try { const r = await post("/api/backup-restore", { name: b.dataset.rs }); toast("Restored. A safety copy was kept as " + r.safety); bkKey = ""; await drawBackup(); } catch (x) { toast(x.message, true); } }));
  v.querySelectorAll("[data-rm]").forEach(b => arm(b, "Delete", async () => { try { await post("/api/backup-delete", { name: b.dataset.rm }); bkKey = ""; await drawBackup(); } catch (x) { toast(x.message, true); } }));
}
setInterval(() => { if (view === "backup" && !document.hidden && !document.activeElement.closest?.("#view button[data-armed]")) drawBackup().catch(() => {}); }, 30000);

async function drawUpdates() {
  const v = $("#view"), u = await api("/api/updates"), s = u.system;
  if (v.dataset.v !== "updates") return;
  v.innerHTML = `<div class="grid two"><div class="card"><h2>Media check</h2>${dl([["Installed", `<b class="mono">v${esc(u.version)}</b> <small class="muted mono">build ${esc(u.build)}</small>`, 1], ["Deployed", stamp(u.deployed)]])}
      ${u.release.enabled ? (u.release.error ? `<p class="note">Latest release: ${esc(u.release.error)}.</p>` : u.release.newer ? `<p><span class="badge warn">v${esc(u.release.latest)} is available</span> <a href="${esc(u.release.url)}" target="_blank" rel="noopener noreferrer">Release notes ↗</a></p>${u.upgrade ? `<p class="note">To update, run: <code>${esc(u.upgrade)}</code></p>` : ""}` : `<p><span class="badge ok">Up to date</span> <small class="muted">latest release v${esc(u.release.latest)}</small></p>`)
        : `<p class="note">Updates are put on the machine from the project folder, and the previous copy of every changed file is kept beside it (named .bak-vNN) in case one needs rolling back. Set MC_UPDATE_CHECK=1 to see new releases here.</p>`}</div>
    <div class="card"><h2>System updates ${s.reboot ? '<span class="badge warn">Restart needed</span>' : s.updates === 0 ? '<span class="badge ok">Up to date</span>' : ""}</h2>
      ${s.updates == null ? '<p class="note">Couldn\'t read the VM\'s update status.</p>' : dl([["Available", s.updates + " package" + (s.updates === 1 ? "" : "s")], ["Security", String(s.security)], ["Last checked", s.checked ? stamp(s.checked) : "–"], ["Restart", s.reboot ? "needed" : "not needed"]])}
      <p class="note">Read-only. This page never installs anything on the VM.</p></div></div>
    <div class="card"><h2>What's changed</h2>${u.changelog.map(c => `<h3 class="vh"><span class="mono">v${esc(c.v)}</span> ${esc(c.title)} <small class="muted">${esc(c.date)}</small></h3><ul class="cl">${c.items.map(i => `<li>${esc(i)}</li>`).join("")}</ul>`).join("") || '<p class="note">No history recorded.</p>'}</div>`;
}
