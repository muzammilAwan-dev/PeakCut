// Clip this: shows the video you are on, lets you choose the main options, and either starts it or sends it to ViralCut's Home box.
const $ = id => document.getElementById(id);
const show = id => { for (const s of ["v-connect", "v-off", "v-novideo", "v-video"]) $(s).hidden = s !== id; };
const say = (text, kind = "") => { $("msg").textContent = text || ""; $("msg").className = kind; };
const fmt = s => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = String(s % 60).padStart(2, "0"); return h ? `${h}:${String(m).padStart(2, "0")}:${x}` : `${m}:${x}`; };
const pill = (text, kind) => { $("status").textContent = text; $("status").className = "pill " + (kind || ""); };
let tab = null, url = null, videoAt = 0, timer = 0;

// ------------------------------------------------------------------ the options, remembered between visits
const FIELDS = { max: "o_max", len: "o_len", captions: "o_captions", quality: "o_quality", mode: "o_mode" };
function readOpts() {
  const [min_len, max_len] = $("o_len").value.split("-").map(Number);
  const o = { max_clips: Number($("o_max").value), min_len, max_len, captions: $("o_captions").value, quality: Number($("o_quality").value), mode: $("o_mode").value };
  if ($("from").checked && videoAt > 30) o.range_start = Math.floor(videoAt);
  return o;
}
async function loadOpts(defaults) {
  const { opts } = await chrome.storage.local.get("opts");
  const d = defaults || {}, o = opts || {};
  const pick = (k, fallback) => o[k] ?? d[k] ?? fallback;
  const set = (id, v) => { const el = $(id); if ([...el.options].some(x => x.value === String(v))) el.value = String(v); };
  set("o_max", pick("max", d.max_clips || 6)); set("o_captions", pick("captions", d.captions || "en")); set("o_quality", pick("quality", d.quality || 720)); set("o_mode", pick("mode", d.mode || "stream"));
  const len = o.len || `${d.min_len || 15}-${d.max_len || 60}`;
  set("o_len", len);
}
function saveOpts() {
  const o = {}; for (const [k, id] of Object.entries(FIELDS)) o[k] = $(id).value;
  chrome.storage.local.set({ opts: o });
}
for (const id of Object.values(FIELDS)) $(id).addEventListener("change", saveOpts);

// ------------------------------------------------------------------ what the page is
async function pageVideoTime() {      // where the person is in the video (only on YouTube, only to offer "from here on")
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: () => { const v = document.querySelector("video"); return v && isFinite(v.currentTime) ? Math.floor(v.currentTime) : 0; } });
    return Number(r && r.result) || 0;
  } catch { return 0; }
}

async function start() {
  const saved = await chrome.storage.local.get(["server", "token"]);
  $("server").value = saved.server || VC_DEFAULT_SERVER;
  [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  url = tab && tab.url ? vcVideoUrl(tab.url) : null;
  if (!saved.token) { pill("Not connected", "bad"); show("v-connect"); $("recent").hidden = true; $("code").focus(); return; }
  const st = await vcCall("/api/ext/state");
  if (st.offline) { pill("ViralCut is off", "bad"); show("v-off"); $("recent").hidden = true; return; }
  if (st.status === 401) { pill("Not connected", "bad"); show("v-connect"); say("The connection was replaced. Connect again.", "bad"); return; }
  if (!st.ok) { pill("Problem", "bad"); show("v-off"); say(st.data.detail || "ViralCut said no.", "bad"); return; }
  pill(st.data.running ? `${st.data.running} working` : "Connected", "ok");
  drawRecent(st.data.recent);
  if (!url) { show("v-novideo"); return; }
  show("v-video");
  await loadOpts(st.data.defaults);
  $("vtitle").textContent = (tab.title || "").replace(/ - YouTube$/, "") || url;
  $("vsub").textContent = "Looking up the video...";
  videoAt = /youtu/.test(url) ? await pageVideoTime() : 0;
  if (videoAt > 30) { $("fromrow").hidden = false; $("fromat").textContent = fmt(videoAt); }
  const p = await vcCall("/api/ext/preview", { url });
  if (p.ok) {
    $("vtitle").textContent = p.data.title; $("vsub").textContent = [p.data.uploader, p.data.is_live ? "Live now" : fmt(p.data.duration)].filter(Boolean).join(" · ");
    if (p.data.thumb) $("thumb").style.backgroundImage = `url("${p.data.thumb}")`;
    if (p.data.is_live) { $("vwarn").hidden = false; $("vwarn").textContent = "This is a live stream. It can only be clipped once it has ended, or from Creators in ViralCut."; }
  } else $("vsub").textContent = p.status === 503 ? "YouTube is limiting ViralCut for now." : "";
}

function drawRecent(list) {
  const ul = $("rlist"); ul.replaceChildren();
  $("recent").hidden = !list || !list.length;
  for (const j of list || []) {
    const li = document.createElement("li"), t = document.createElement("span"), s = document.createElement("span");
    t.textContent = j.title || "Video"; t.title = j.title || "";
    const kind = j.status === "done" ? "done" : j.status === "error" || j.status === "failed" ? "err" : "run";
    s.className = "st " + kind;
    s.textContent = kind === "done" ? `${j.clips} clip${j.clips === 1 ? "" : "s"}` : kind === "err" ? "Failed" : j.status === "queued" ? "Waiting" : j.clips ? `${j.clips} ready` : "Working";
    li.append(t, s); li.addEventListener("click", () => vcOpen("/app")); ul.append(li);
  }
}
async function refreshRecent() {
  if (document.hidden) return;
  const st = await vcCall("/api/ext/state");
  if (st.ok) { drawRecent(st.data.recent); pill(st.data.running ? `${st.data.running} working` : "Connected", "ok"); }
}

// ------------------------------------------------------------------ buttons
$("go").addEventListener("click", async () => {
  if (!url) return;
  $("go").disabled = $("later").disabled = true; say("Starting...");
  const r = await vcCall("/api/ext/clip", { url, mode: "start", options: readOpts(), title: tab.title || "" });
  if (r.ok) { say("Started. ViralCut is making your clips now.", "ok"); refreshRecent(); }
  else { say(r.offline ? "ViralCut is not running." : r.status === 401 ? "Connect again." : r.data.detail || "ViralCut said no (" + r.status + ").", "bad"); $("go").disabled = $("later").disabled = false; return; }
  vcSendYouTubeCookies();
  setTimeout(() => { $("go").disabled = $("later").disabled = false; }, 2500);
});
$("later").addEventListener("click", async () => {
  if (!url) return;
  $("later").disabled = true;
  const r = await vcCall("/api/ext/clip", { url, mode: "inbox", title: tab.title || "" });
  if (r.ok) { vcSendYouTubeCookies(); await vcOpen("/app"); window.close(); }
  else { say(r.data.detail || "ViralCut said no.", "bad"); $("later").disabled = false; }
});
$("pair").addEventListener("click", async () => {
  const code = $("code").value.replace(/\D/g, "");
  if (code.length !== 6) return say("Type the 6 digits shown in ViralCut.", "bad");
  $("pair").disabled = true; say("Connecting...");
  await chrome.storage.local.set({ server: vcServer($("server").value) || VC_DEFAULT_SERVER });
  const r = await vcCall("/api/ext/pair", { code });
  $("pair").disabled = false;
  if (r.ok && r.data.token) { await chrome.storage.local.set({ token: r.data.token }); say(""); $("code").value = ""; start(); }
  else say(r.offline ? "ViralCut is not running." : r.data.detail || "That did not work.", "bad");
});
$("code").addEventListener("input", () => { const d = $("code").value.replace(/\D/g, "").slice(0, 6); $("code").value = d.length > 3 ? d.slice(0, 3) + " " + d.slice(3) : d; if (d.length === 6) $("pair").click(); });
$("code").addEventListener("keydown", e => { if (e.key === "Enter") $("pair").click(); });
$("retry").addEventListener("click", () => { say(""); start(); });
for (const id of ["open0", "open1"]) $(id).addEventListener("click", () => vcOpen("/app"));
$("save").addEventListener("click", async () => {
  const server = vcServer($("server").value);
  if (!server) return say("The address must be this computer, for example http://127.0.0.1:8765", "bad");
  const token = $("token").value.trim();
  await chrome.storage.local.set(token ? { server, token } : { server });
  $("token").value = ""; say("Saved.", "ok"); start();
});
$("forget").addEventListener("click", async () => { await chrome.storage.local.remove("token"); say("Disconnected.", "ok"); start(); });

$("share").addEventListener("change", async () => {
  if ($("share").checked) {
    const granted = await chrome.permissions.request({ permissions: ["cookies"], origins: ["https://*.youtube.com/*"] });   // asked now, from your click, and only for YouTube
    if (!granted) { $("share").checked = false; return say("Not allowed, so nothing is shared.", "bad"); }
    await chrome.storage.local.set({ shareYT: true });
    const r = await vcSendYouTubeCookies();
    say(r.message, r.ok ? "ok" : "bad");
  } else {
    await chrome.storage.local.set({ shareYT: false });
    await chrome.permissions.remove({ permissions: ["cookies"], origins: ["https://*.youtube.com/*"] }).catch(() => {});
    say("Sharing is off. (In ViralCut you can also press Forget.)", "ok");
  }
});
chrome.storage.local.get("shareYT").then(s => { $("share").checked = !!s.shareYT; });
timer = setInterval(refreshRecent, 4000);
start();
