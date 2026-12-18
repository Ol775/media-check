document.getElementById("f").addEventListener("submit", async e => {
  e.preventDefault();
  const msg = document.getElementById("msg"), btn = e.target.querySelector("button");
  btn.disabled = true; msg.textContent = "";
  try {
    const r = await fetch("/api/login", { method: "POST", headers: { "X-Requested-With": "media-check", "Content-Type": "application/json" }, body: JSON.stringify({ password: document.getElementById("pw").value }) });
    if (r.ok) return location.replace("/");
    msg.textContent = (await r.json().catch(() => ({}))).error || "Couldn't sign in.";
  } catch { msg.textContent = "Couldn't reach the server."; }
  btn.disabled = false;
  document.getElementById("pw").select();
});
