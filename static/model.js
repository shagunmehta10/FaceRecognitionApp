const $ = id => document.getElementById(id);
function render(meta) {
  const ev = meta.evaluation, t = $("tiles"); t.replaceChildren();
  const tiles = [["Test accuracy", ev ? (ev.accuracy * 100).toFixed(1) + "%" : "n/a"], ["Macro F1", ev ? ev.macro_f1.toFixed(2) : "n/a"],
    ["Test images", ev ? ev.n_test : 0], ["Training images", meta.train_images], ["Model file", meta.model_size_mb + " MB"]];
  tiles.forEach(([l, v]) => t.append(el("div", { class: "tile" }, el("b", {}, v), el("span", {}, l))));
  const c = meta.calibration;
  $("calib").textContent = c
    ? "Faces further than " + meta.threshold + " are called unknown. On a quick calibration (" + c.genuine_samples + " known-person tests, " + c.impostor_samples + " stranger images) this accepted " +
      Math.round(c.true_accept_rate * 100) + "% of known people and rejected " + Math.round(c.true_reject_rate * 100) + "% of strangers. Small sample — treat as indicative."
    : "Using a default cut-off of " + meta.threshold + " (not enough data to calibrate).";
  $("params").textContent = "LBPH radius " + meta.params.radius + ", neighbors " + meta.params.neighbors + ", grid " + meta.params.grid + ", face " + meta.params.face_size + "px";
  $("when").textContent = "Trained " + fmtTime(meta.trained_at);
  const cm = $("cm"); cm.replaceChildren(); $("pc").replaceChildren();
  if (!ev) return;
  const n = ev.labels.length; cm.style.gridTemplateColumns = "repeat(" + (n + 1) + ",minmax(26px,1fr))";
  cm.append(el("div", { class: "c h" }, ""));
  ev.labels.forEach(l => cm.append(el("div", { class: "c h" }, l)));
  ev.confusion.forEach((row, i) => {
    cm.append(el("div", { class: "c h" }, ev.labels[i]));
    const mx = Math.max(1, ...row);
    row.forEach((v, j) => cm.append(el("div", { class: "c", style: v ? "background:" + (i === j ? "rgba(18,128,92," : "rgba(180,40,31,") + (0.25 + 0.75 * v / mx) + ");color:#fff" : "" }, v || "")));
  });
  ev.labels.forEach(l => { const p = ev.per_class[l]; if (p) $("pc").append(el("tr", {}, el("td", {}, "Subject " + String(l).padStart(2, "0")), el("td", {}, p.precision.toFixed(2)), el("td", {}, p.recall.toFixed(2)), el("td", {}, p["f1-score"].toFixed(2)))); });
}
async function load() { try { render((await api("/api/model")).meta); } catch (e) { toast(e.message, true); } }
$("retrain").onclick = async () => {
  $("retrain").disabled = true; $("retrain").textContent = "Training…";
  try { render((await api("/api/retrain", { method: "POST" })).meta); toast("Model retrained"); } catch (e) { toast(e.message, true); }
  $("retrain").disabled = false; $("retrain").textContent = "Retrain now";
};
load();
