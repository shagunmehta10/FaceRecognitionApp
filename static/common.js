/* shared helpers */
function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) n.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null) n.append(k.nodeType ? k : document.createTextNode(k));
  return n;
}
function toast(msg, isErr) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.className = "show" + (isErr ? " err" : "");
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.className = ""), 3800);
}
function askToken() {
  return new Promise(resolve => {
    const input = el("input", { type: "password", placeholder: "Admin token", autocomplete: "off" });
    const dlg = el("dialog", {},
      el("h3", {}, "Admin token needed"),
      el("p", { class: "muted small", style: "margin:6px 0 12px" }, "This server protects people, activity and retraining."),
      input,
      el("div", { class: "row", style: "margin-top:14px;justify-content:flex-end" },
        el("button", { class: "ghost", onclick: () => { dlg.close(); resolve(null); } }, "Cancel"),
        el("button", { onclick: () => { dlg.close(); resolve(input.value); } }, "Unlock")));
    document.body.append(dlg); dlg.showModal();
    input.addEventListener("keydown", e => { if (e.key === "Enter") { dlg.close(); resolve(input.value); } });
    dlg.addEventListener("close", () => dlg.remove());
  });
}
/* fetch wrapper: JSON in/out, handles the optional admin token */
async function api(url, opts = {}, retried = false) {
  opts.headers = Object.assign({}, opts.headers, { "X-Admin-Token": sessionStorage.getItem("admin") || "" });
  let res;
  try { res = await fetch(url, opts); }
  catch { throw new Error("Cannot reach the server. Is it still running?"); }
  if (res.status === 401 && !retried) {
    const tok = await askToken();
    if (tok == null) throw new Error("Admin token required.");
    sessionStorage.setItem("admin", tok);
    return api(url, opts, true);
  }
  if (res.status === 401) sessionStorage.removeItem("admin");
  const ct = res.headers.get("content-type") || "";
  if (!ct.includes("json")) { if (!res.ok) throw new Error("Server error " + res.status); return res; }
  const data = await res.json();
  if (!res.ok || data.ok === false) { const e = new Error(data.error || "Request failed"); e.data = data; throw e; }
  return data;
}
function fmtTime(iso) {
  const d = new Date(iso); return isNaN(d) ? iso : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}
/* grab a JPEG blob from a <video> */
function frameBlob(video, maxW = 640, q = 0.85) {
  const w = Math.min(video.videoWidth, maxW), h = Math.round(w * video.videoHeight / video.videoWidth);
  const c = document.createElement("canvas"); c.width = w; c.height = h;
  c.getContext("2d").drawImage(video, 0, 0, w, h);
  return new Promise(res => c.toBlob(res, "image/jpeg", q));
}
