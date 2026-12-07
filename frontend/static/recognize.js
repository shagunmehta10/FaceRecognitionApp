const $ = id => document.getElementById(id);
const stage = $("stage"), video = $("video"), still = $("still"), overlay = $("overlay");
let stream = null, live = false, busy = false, lastSig = "", lastLogAt = 0, timer = null;

function fitStage(w, h) {
  stage.style.aspectRatio = w + " / " + h;
  stage.style.maxWidth = Math.round(Math.min(window.innerHeight * 0.68, 900) * w / h) + "px";
  stage.style.margin = "0 auto";
}
function draw(faces, w, h) {
  const r = stage.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  overlay.width = r.width * dpr; overlay.height = r.height * dpr;
  const g = overlay.getContext("2d"); g.scale(dpr, dpr);
  const sx = r.width / w, sy = r.height / h;
  faces.forEach(f => {
    const [x, y, bw, bh] = f.box, X = x * sx, Y = y * sy, W = bw * sx, H = bh * sy, L = Math.max(14, Math.min(W, H) * 0.22);
    const col = f.status === "recognized" ? "#2fd39a" : "#ff6b57";
    g.strokeStyle = col; g.lineWidth = 3; g.beginPath();
    [[X, Y, 1, 1], [X + W, Y, -1, 1], [X, Y + H, 1, -1], [X + W, Y + H, -1, -1]].forEach(([cx, cy, dx, dy]) => {
      g.moveTo(cx + dx * L, cy); g.lineTo(cx, cy); g.lineTo(cx, cy + dy * L);
    });
    g.stroke();
    const text = f.status === "recognized" ? f.name : "Unknown";
    g.font = "600 14px 'IBM Plex Sans',sans-serif";
    const tw = g.measureText(text).width + 14, ty = Y > 28 ? Y - 26 : Y + H + 4;
    g.fillStyle = col; g.fillRect(X, ty, tw, 22);
    g.fillStyle = "#0b1522"; g.fillText(text, X + 7, ty + 16);
  });
}
function readout(faces, threshold) {
  const box = $("readout"); box.replaceChildren();
  if (!faces.length) { box.append(el("p", { class: "empty-note" }, "No face found. Try a larger, front-facing, well-lit face.")); }
  faces.forEach((f, i) => {
    const ok = f.status === "recognized";
    box.append(el("div", { class: "face " + (ok ? "ok" : "no") },
      el("div", { class: "row", style: "justify-content:space-between" },
        el("span", { class: "who" }, ok ? f.name : "Unknown person"),
        el("span", { class: "pill " + (ok ? "ok" : "no") }, ok ? "Recognized" : "Not enrolled")),
      el("div", { class: "muted small", style: "margin-top:4px" },
        faces.length > 1 ? "Face " + (i + 1) + " · " : "", "match distance ", el("span", { class: "mono" }, f.distance),
        ok ? "" : " (above the " + threshold + " cut-off)"),
      el("div", { class: "meter", title: "Heuristic closeness, not a probability" }, el("i", { style: "width:" + f.strength + "%" }))));
  });
  $("thr").textContent = "Lower distance = closer match. Faces beyond " + threshold + " are called unknown (threshold calibrated at training time).";
}
async function recognize(blob, log) {
  const fd = new FormData(); fd.append("image", blob, "frame.jpg");
  if (log) { fd.append("log", "1"); fd.append("source", live ? "camera" : "upload"); }
  return api("/api/recognize", { method: "POST", body: fd });
}
async function showFile(file) {
  if (!file) return;
  stopLive(); stopCamera();
  still.onload = async () => {
    fitStage(still.naturalWidth, still.naturalHeight); stage.className = "stage has-still";
    $("readout").replaceChildren(el("p", { class: "empty-note" }, "Analysing…"));
    try {
      const r = await recognize(file, true);
      draw(r.faces, r.width, r.height); readout(r.faces, r.threshold);
    } catch (e) { toast(e.message, true); $("readout").replaceChildren(el("p", { class: "empty-note" }, e.message)); }
  };
  still.src = URL.createObjectURL(file);
}
$("pick").onclick = () => $("file").click();
$("file").onchange = e => { showFile(e.target.files[0]); e.target.value = ""; };
["dragenter", "dragover"].forEach(t => stage.addEventListener(t, e => { e.preventDefault(); stage.classList.add("drag"); }));
["dragleave", "drop"].forEach(t => stage.addEventListener(t, e => { e.preventDefault(); stage.classList.remove("drag"); }));
stage.addEventListener("drop", e => showFile(e.dataTransfer.files[0]));

async function startCamera() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast("Camera needs https:// or http://localhost — open the app at http://127.0.0.1:5000", true); return;
  }
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 960 }, facingMode: "user" }, audio: false });
  } catch { toast("Camera blocked or not found. Allow camera access in the browser address bar.", true); return; }
  video.srcObject = stream; await video.play();
  fitStage(video.videoWidth || 640, video.videoHeight || 480);
  stage.className = "stage has-video"; $("camToggle").textContent = "Stop camera"; $("liveToggle").disabled = false;
  overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
}
function stopCamera() {
  if (!stream) return;
  stream.getTracks().forEach(t => t.stop()); stream = null; video.srcObject = null;
  stage.className = "stage"; $("camToggle").textContent = "Start camera"; $("liveToggle").disabled = true;
}
$("camToggle").onclick = () => (stream ? (stopLive(), stopCamera()) : startCamera());

function setLive(on) {
  live = on; $("liveDot").hidden = !on; $("liveLabel").textContent = on ? "Stop live recognition" : "Live recognition";
}
function stopLive() { setLive(false); clearTimeout(timer); }
async function tick() {
  if (!live || !stream) return;
  if (!busy && video.videoWidth) {
    busy = true;
    try {
      const blob = await frameBlob(video, 480, 0.8);
      // log only when who is in frame changes (or every 20 s) so the activity log is not spammed
      const probe = await recognize(blob, false);
      const sig = probe.faces.map(f => f.label ?? "u").sort().join(",");
      draw(probe.faces, probe.width, probe.height); readout(probe.faces, probe.threshold);
      if (probe.faces.length && (sig !== lastSig || Date.now() - lastLogAt > 20000)) {
        lastSig = sig; lastLogAt = Date.now();
        recognize(blob, true).catch(() => {});
      }
    } catch (e) { toast(e.message, true); stopLive(); }
    busy = false;
  }
  timer = setTimeout(tick, 350);
}
$("liveToggle").onclick = () => {
  if (live) { stopLive(); return; }
  setLive(true); lastSig = ""; tick();
};
window.addEventListener("resize", () => { if (stream) fitStage(video.videoWidth, video.videoHeight); });
