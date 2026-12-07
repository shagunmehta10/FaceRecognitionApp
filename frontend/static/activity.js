const $ = id => document.getElementById(id);
async function load() {
  try {
    const q = $("filter").value ? "?status=" + $("filter").value : "";
    const { rows, stats } = await api("/api/log" + q);
    const t = $("tiles"); t.replaceChildren();
    [["Total", stats.total], ["Recognized", stats.recognized], ["Unknown", stats.unknown], ["People known", stats.people]]
      .forEach(([l, v]) => t.append(el("div", { class: "tile" }, el("b", {}, v), el("span", {}, l))));
    const max = Math.max(1, ...stats.daily.map(d => d.n)), bars = $("bars"); bars.replaceChildren();
    stats.daily.forEach(d => bars.append(el("div", { title: d.day + ": " + d.n },
      el("span", {}, d.n || ""), el("i", { style: "height:" + Math.round(d.n / max * 80) + "px" }), el("span", {}, d.day.slice(8)))));
    $("top").replaceChildren(...(stats.top.length ? stats.top.map(p => el("div", {}, p.name + " — " + p.n)) : ["Nothing yet."]));
    const body = $("rows"); body.replaceChildren();
    if (!rows.length) body.append(el("tr", {}, el("td", { colspan: 5, class: "muted" }, "No activity yet. Try the Recognize page.")));
    rows.forEach(r => body.append(el("tr", {},
      el("td", {}, fmtTime(r.ts)),
      el("td", {}, el("span", { class: "pill " + (r.status === "recognized" ? "ok" : "no") }, r.status)),
      el("td", {}, r.name || "—"), el("td", { class: "mono" }, r.distance ?? "—"), el("td", {}, r.source))));
  } catch (e) { $("rows").replaceChildren(el("tr", {}, el("td", { colspan: 5, class: "muted" }, e.message))); }
}
$("filter").onchange = load;
$("clear").onclick = async () => {
  if (!confirm("Delete the whole activity log?")) return;
  try { const r = await api("/api/log", { method: "DELETE" }); toast(r.deleted + " rows deleted"); load(); } catch (e) { toast(e.message, true); }
};
$("csv").onclick = async () => {
  try {
    const res = await api("/api/log.csv"); const blob = await res.blob();
    const a = el("a", { href: URL.createObjectURL(blob), download: "recognition_log.csv" }); document.body.append(a); a.click(); a.remove();
  } catch (e) { toast(e.message, true); }
};
load();
