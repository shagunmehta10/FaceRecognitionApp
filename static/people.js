const $ = id => document.getElementById(id);
let picked = [];   // File/Blob objects waiting for enrolment
let camStream = null;

async function load() {
  try {
    const { people } = await api("/api/people");
    $("count").textContent = people.length + " people";
    const box = $("people"); box.replaceChildren();
    people.forEach(p => box.append(el("div", { class: "person" },
      el("div", { class: "nm" }, p.name),
      el("div", { class: "row" },
        el("span", { class: "pill " + (p.source === "demo" ? "demo" : "ok") }, p.source === "demo" ? "Demo dataset" : "Enrolled"),
        el("span", { class: "muted small mono" }, "id " + p.label)),
      el("div", { class: "muted small" }, p.source === "demo" ? "Yale face dataset" : p.images + " face crops · consent " + fmtTime(p.consent_at)),
      el("div", { class: "row" },
        el("button", { class: "ghost", onclick: () => rename(p) }, "Rename"),
        p.source === "enrolled" ? el("button", { class: "danger", onclick: () => remove(p) }, "Delete") : null))));
  } catch (e) { $("people").replaceChildren(el("p", { class: "empty-note" }, e.message)); }
}
async function rename(p) {
  const name = prompt("New name for " + p.name + ":", p.name);
  if (!name || !name.trim()) return;
  try { await api("/api/people/" + p.label, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) }); toast("Renamed"); load(); }
  catch (e) { toast(e.message, true); }
}
async function remove(p) {
  if (!confirm("Delete " + p.name + "? Their face data is erased and the model is retrained.")) return;
  try { await api("/api/people/" + p.label, { method: "DELETE" }); toast(p.name + " deleted"); load(); }
  catch (e) { toast(e.message, true); }
}

function refreshPicked() {
  const t = $("thumbs"); t.replaceChildren();
  picked.forEach(f => t.append(el("img", { src: URL.createObjectURL(f), alt: "" })));
  $("enroll").disabled = !(picked.length >= 1 && $("name").value.trim() && $("consent").checked);
  $("enrollMsg").textContent = picked.length ? picked.length + " photo(s) ready (3+ with a clear face are needed)." : "";
}
$("drop").onclick = () => $("files").click();
$("drop").onkeydown = e => { if (e.key === "Enter" || e.key === " ") $("files").click(); };
$("files").onchange = e => { picked = picked.concat([...e.target.files]).slice(0, 20); e.target.value = ""; refreshPicked(); };
["dragenter", "dragover"].forEach(t => $("drop").addEventListener(t, e => { e.preventDefault(); $("drop").classList.add("drag"); }));
["dragleave", "drop"].forEach(t => $("drop").addEventListener(t, e => { e.preventDefault(); $("drop").classList.remove("drag"); }));
$("drop").addEventListener("drop", e => { picked = picked.concat([...e.dataTransfer.files].filter(f => f.type.startsWith("image/"))).slice(0, 20); refreshPicked(); });
["name", "consent"].forEach(id => $(id).addEventListener("input", refreshPicked));

$("camBtn").onclick = async () => {
  if (camStream) { camStream.getTracks().forEach(t => t.stop()); camStream = null; $("cam").style.display = "none"; $("burstBtn").hidden = true; $("camBtn").textContent = "Use camera"; return; }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { toast("Camera needs http://localhost or https", true); return; }
  try { camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false }); }
  catch { toast("Camera blocked or not found.", true); return; }
  $("cam").srcObject = camStream; await $("cam").play(); $("cam").style.display = "block";
  $("burstBtn").hidden = false; $("camBtn").textContent = "Stop camera";
};
$("burstBtn").onclick = async () => {
  const btn = $("burstBtn"); btn.disabled = true;
  for (let i = 1; i <= 8; i++) {
    btn.textContent = "Capturing " + i + "/8 — turn your head slightly";
    picked.push(await frameBlob($("cam"), 800, 0.9));
    refreshPicked(); await new Promise(r => setTimeout(r, 650));
  }
  picked = picked.slice(-20); btn.textContent = "Capture 8 photos"; btn.disabled = false; refreshPicked();
};

$("enroll").onclick = async () => {
  const fd = new FormData();
  fd.append("name", $("name").value.trim()); fd.append("consent", $("consent").checked ? "true" : "false");
  picked.forEach((f, i) => fd.append("images", f, f.name || "capture" + i + ".jpg"));
  $("enroll").disabled = true; $("enroll").textContent = "Training…";
  try {
    const r = await api("/api/people", { method: "POST", body: fd });
    toast(r.name + " enrolled using " + r.used + " photos");
    picked = []; $("name").value = ""; $("consent").checked = false; refreshPicked(); load();
  } catch (e) {
    const rej = e.data && e.data.rejected && e.data.rejected.length ? " Skipped: " + e.data.rejected.map(r => r.reason).join(", ") + "." : "";
    $("enrollMsg").textContent = e.message + rej; toast(e.message, true);
  }
  $("enroll").textContent = "Enroll & retrain"; refreshPicked();
};
load();
