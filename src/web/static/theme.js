(function () {
  var k = "mc-theme", d = document.documentElement, q = matchMedia("(prefers-color-scheme: light)"), m = "auto";
  try { m = localStorage.getItem(k) || "auto"; } catch (e) {}
  var bar = { light: "#f6f7f9", dark: "#1b1d22", oled: "#000000" };
  function apply() {
    var r = m === "auto" ? (q.matches ? "light" : "dark") : m;
    d.dataset.theme = r; d.dataset.pref = m;
    var t = document.querySelector("meta[name=theme-color]"), c = document.querySelector("meta[name=color-scheme]");
    if (t) t.content = bar[r]; if (c) c.content = r === "light" ? "light" : "dark";
  }
  apply(); q.addEventListener("change", apply);
  window.setTheme = function (v) { m = v; try { localStorage.setItem(k, v); } catch (e) {} apply(); };
})();
