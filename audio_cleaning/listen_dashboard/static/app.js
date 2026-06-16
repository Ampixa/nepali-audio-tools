let samples = [];
let currentIndex = 0;
let labels = {};
let labelFlushTimer = null;
let currentMode = "random";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);
const modeSel = $("#modeFilter");
const sourceSel = $("#sourceFilter");
const laneSel = $("#laneFilter");
const listeningLaneSel = $("#listeningLaneFilter");
const minSnrIn = $("#minSnr");
const maxSnrIn = $("#maxSnr");
const batchIn = $("#batchSize");
const stratifySel = $("#stratify");
const progressDiv = $("#progress");

function setControlsVisible() {
  const isPack = modeSel.value === "listening_pack";
  $("#sourceControl").style.display = isPack ? "none" : "";
  $("#laneControl").style.display = isPack ? "none" : "";
  $("#listeningLaneControl").style.display = isPack ? "" : "none";
  $("#minSnrControl").style.display = isPack ? "none" : "";
  $("#maxSnrControl").style.display = isPack ? "none" : "";
  $("#batchSizeControl").style.display = isPack ? "none" : "";
  $("#stratifyControl").style.display = isPack ? "none" : "";
  $("#noisyBtn").style.display = isPack ? "none" : "";
  progressDiv.style.display = isPack ? "" : "none";
}

async function loadStats() {
  const res = await fetch("/api/stats");
  const s = await res.json();
  $("#stats").innerHTML = `
    <span>Total rows: ${s.total_rows.toLocaleString()}</span>
    <span>Labeled: ${s.labeled_rows.toLocaleString()}</span>
    ${s.listening_pack_rows ? `<span>Listening pack: ${s.listening_pack_labeled.toLocaleString()} / ${s.listening_pack_rows.toLocaleString()}</span>` : ""}
  `;

  const oldSource = sourceSel.value;
  sourceSel.innerHTML = '<option value="">any source</option>' +
    Object.entries(s.sources).map(([k, v]) => `<option value="${k}">${k === "null" ? "unspecified" : k} (${v.toLocaleString()})</option>`).join("");
  sourceSel.value = oldSource;

  const oldLane = laneSel.value;
  laneSel.innerHTML = '<option value="">any lane</option>' +
    Object.entries(s.lanes).map(([k, v]) => `<option value="${k}">${k === "null" ? "unspecified" : k} (${v.toLocaleString()})</option>`).join("");
  laneSel.value = oldLane;

  const oldListeningLane = listeningLaneSel.value;
  listeningLaneSel.innerHTML = '<option value="">all 640</option>' +
    Object.entries(s.listening_pack_lanes || {}).map(([k, v]) => `<option value="${k}">${k} (${v.toLocaleString()})</option>`).join("");
  listeningLaneSel.value = oldListeningLane;
}

async function loadBatch() {
  currentMode = modeSel.value;
  setControlsVisible();
  labels = {};

  if (currentMode === "listening_pack") {
    const params = new URLSearchParams();
    if (listeningLaneSel.value) params.set("lane", listeningLaneSel.value);
    const res = await fetch("/api/listening_pack?" + params.toString());
    const data = await res.json();
    samples = data.samples;
    currentIndex = 0;
    render();
    updateProgress();
    focusCurrent(true);
  } else {
    const params = new URLSearchParams();
    params.set("n", batchIn.value || 10);
    if (sourceSel.value) params.set("source", sourceSel.value);
    if (laneSel.value) params.set("lane", laneSel.value);
    if (minSnrIn.value) params.set("min_snr", minSnrIn.value);
    if (maxSnrIn.value) params.set("max_snr", maxSnrIn.value);
    params.set("stratify", stratifySel.value);

    const res = await fetch("/api/sample?" + params.toString());
    const data = await res.json();
    samples = data.samples;
    currentIndex = 0;
    render();
    focusCurrent(true);
  }
}

function render() {
  const container = $("#samples");
  container.innerHTML = "";
  samples.forEach((s, i) => {
    const div = document.createElement("div");
    div.className = "sample" + (i === currentIndex ? " active" : "") + " pending";
    div.id = `sample-${i}`;
    div.dataset.index = i;
    div.addEventListener("click", () => selectSample(i));

    const metaParts = [`#${i + 1}`];
    if (s.source) metaParts.push(s.source);
    if (s.lane || s.package_lane) metaParts.push(s.lane || s.package_lane);
    if (s.duration_sec != null) metaParts.push(`${Number(s.duration_sec).toFixed(2)}s`);
    if (s.estimated_snr_db != null) metaParts.push(`SNR ${Number(s.estimated_snr_db).toFixed(1)}dB`);
    if (s.bucket) metaParts.push(`bucket: ${s.bucket}`);
    if (s.risk_flags) metaParts.push(`risk: ${s.risk_flags}`);
    if (s.emotion_top) metaParts.push(s.emotion_top);

    const audioUrl = s.audio_url || `/api/audio/${s.shard_idx}/${encodeURIComponent(s.shard_key)}`;

    div.innerHTML = `
      <header>
        <div class="meta">${metaParts.join(" · ")}</div>
        <div class="status pending">pending</div>
      </header>
      <div class="text" dir="ltr">${escapeHtml(s.text)}</div>
      <audio id="audio-${i}" controls src="${audioUrl}" preload="${i === 0 ? "auto" : "none"}"></audio>
      <div class="actions">
        <button class="keepBtn" onclick="event.stopPropagation(); label(${i}, 'keep')">Keep (1)</button>
        <button class="rejectBtn" onclick="event.stopPropagation(); label(${i}, 'reject')">Reject (2)</button>
        <button class="unsureBtn" onclick="event.stopPropagation(); label(${i}, 'unsure')">Unsure (3)</button>
      </div>
    `;
    container.appendChild(div);
  });
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

function selectSample(i) {
  currentIndex = i;
  updateActiveVisuals();
  playCurrent();
}

function label(i, decision) {
  const s = samples[i];
  labels[s.id] = {
    id: s.id,
    label: decision,
    sample: s,
    listening_pack: currentMode === "listening_pack",
  };
  updateCard(i, decision);
  toast(`Saved ${decision} for sample #${i + 1}`);
  scheduleSave();

  if (i === currentIndex && currentIndex < samples.length - 1) {
    currentIndex++;
    updateActiveVisuals();
    updateProgress();
    playCurrent();
  }
}

function updateCard(i, decision) {
  const div = $(`#sample-${i}`);
  if (!div) return;
  div.classList.remove("pending", "keep", "reject", "unsure");
  div.classList.add(decision);
  const badge = div.querySelector(".status");
  badge.className = "status " + decision;
  badge.textContent = decision;
}

function updateActiveVisuals() {
  $$(".sample").forEach((d, i) => {
    d.classList.toggle("active", i === currentIndex);
  });
}

function updateProgress() {
  if (currentMode !== "listening_pack" || !samples.length) {
    progressDiv.style.display = "none";
    return;
  }
  progressDiv.style.display = "";
  progressDiv.innerHTML = `Listening pack progress: <span>${currentIndex + 1} / ${samples.length}</span> (${((currentIndex + 1) / samples.length * 100).toFixed(1)}%)`;
}

function next() {
  if (currentIndex < samples.length - 1) {
    currentIndex++;
    updateActiveVisuals();
    updateProgress();
    playCurrent();
  }
}

function prev() {
  if (currentIndex > 0) {
    currentIndex--;
    updateActiveVisuals();
    updateProgress();
    playCurrent();
  }
}

function focusCurrent(autoplay = false) {
  updateActiveVisuals();
  updateProgress();
  const el = $(`#sample-${currentIndex}`);
  if (el) {
    el.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  if (autoplay) playCurrent();
}

function playCurrent() {
  const audio = $(`#audio-${currentIndex}`);
  if (!audio) return;
  audio.preload = "auto";
  audio.scrollIntoView({ behavior: "smooth", block: "center" });
  const playPromise = audio.play();
  if (playPromise) {
    playPromise.catch((err) => {
      console.warn("Autoplay blocked:", err);
      toast("Click the audio player to start playback", 2000);
    });
  }
}

function scheduleSave() {
  if (labelFlushTimer) clearTimeout(labelFlushTimer);
  labelFlushTimer = setTimeout(saveLabels, 500);
}

async function saveLabels() {
  const payload = Object.values(labels);
  if (!payload.length) return;
  const res = await fetch("/api/labels", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    toast("Failed to save labels", 3000);
    return;
  }
  labels = {};
  loadStats();
}

function toast(msg, ms = 1200) {
  let t = $("#toast");
  if (!t) {
    t = document.createElement("div");
    t.id = "toast";
    t.style.cssText = "position:fixed;bottom:1rem;right:1rem;background:#38bdf8;color:#0f172a;padding:.6rem 1rem;border-radius:.4rem;font-weight:600;z-index:1000;opacity:0;transition:opacity .2s;";
    document.body.appendChild(t);
  }
  t.textContent = msg;
  t.style.opacity = "1";
  setTimeout(() => { t.style.opacity = "0"; }, ms);
}

async function exportLabels() {
  await saveLabels();
  const res = await fetch("/api/labels");
  const data = await res.json();
  const blob = new Blob([data.labels.map((l) => JSON.stringify(l)).join("\n")], { type: "application/jsonl" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "human_listening_labels.jsonl";
  a.click();
  URL.revokeObjectURL(url);
}

function loadNoisyBatch() {
  modeSel.value = "random";
  setControlsVisible();
  sourceSel.value = "null";
  laneSel.value = "";
  minSnrIn.value = "";
  maxSnrIn.value = "15";
  stratifySel.value = "none";
  loadBatch();
}

document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT" || e.target.tagName === "TEXTAREA") return;
  if (e.code === "Space") {
    e.preventDefault();
    const audio = $(`#audio-${currentIndex}`);
    if (audio) audio.paused ? audio.play() : audio.pause();
  } else if (e.key === "ArrowRight") {
    next();
  } else if (e.key === "ArrowLeft") {
    prev();
  } else if (e.key === "1") {
    label(currentIndex, "keep");
  } else if (e.key === "2") {
    label(currentIndex, "reject");
  } else if (e.key === "3") {
    label(currentIndex, "unsure");
  }
});

modeSel.addEventListener("change", () => { setControlsVisible(); loadBatch(); });
$("#loadBtn").addEventListener("click", loadBatch);
$("#noisyBtn").addEventListener("click", loadNoisyBatch);
$("#exportBtn").addEventListener("click", exportLabels);

loadStats().then(() => { setControlsVisible(); loadBatch(); });
