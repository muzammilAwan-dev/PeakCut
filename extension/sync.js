// Sends the YouTube sign-in of THIS browser to your own ViralCut on this computer, only if you switched it on in the popup.
// Used by the popup (right away) and by background.js (now and then, because YouTube renews these cookies).
const VC_DEFAULT_SERVER = "http://127.0.0.1:8765";

function vcServer(value) {
  let u;
  try { u = new URL((value || VC_DEFAULT_SERVER).trim()); } catch { return null; }
  if (u.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(u.hostname)) return null;
  return u.origin;
}

// Netscape cookie file text: the format yt-dlp reads.
function vcNetscape(cookies) {
  const now = Math.floor(Date.now() / 1000);
  const lines = ["# Netscape HTTP Cookie File"];
  for (const c of cookies) {
    if (!c.name || String(c.value || "").length > 4096) continue;
    const dom = c.domain || "";
    const expiry = c.expirationDate ? Math.floor(c.expirationDate) : now + 30 * 86400;
    lines.push([c.httpOnly ? "#HttpOnly_" + dom : dom, dom.startsWith(".") ? "TRUE" : "FALSE", c.path || "/", c.secure ? "TRUE" : "FALSE", expiry, c.name, c.value].join("\t"));
  }
  return lines.join("\n") + "\n";
}

// Returns {ok, message}. Never throws.
async function vcSendYouTubeCookies() {
  try {
    const saved = await chrome.storage.local.get(["server", "token", "shareYT"]);
    if (!saved.shareYT) return { ok: false, message: "Off." };
    const server = vcServer(saved.server);
    if (!server || !saved.token) return { ok: false, message: "Paste the ViralCut key in Settings first." };
    if (!(await chrome.permissions.contains({ permissions: ["cookies"], origins: ["https://*.youtube.com/*"] }))) return { ok: false, message: "Allow reading YouTube cookies first." };
    const cookies = await chrome.cookies.getAll({ domain: "youtube.com" });
    if (!cookies.length) return { ok: false, message: "Sign in to YouTube in this browser first." };
    const r = await fetch(server + "/api/ext/cookies", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Token": saved.token }, body: JSON.stringify({ cookies: vcNetscape(cookies) }),
    });
    const j = await r.json().catch(() => ({}));
    return r.ok ? { ok: true, message: j.message || "Sent." } : { ok: false, message: j.detail || "ViralCut said no (" + r.status + ")." };
  } catch {
    return { ok: false, message: "Could not reach ViralCut. Is it running on this computer?" };
  }
}


// ---- shared by the popup and the background page --------------------------------------------------------------
// The video address, without the parts that only mean "where I was" (list, time, tracking), or null if it is not a video page.
function vcVideoUrl(raw) {
  let u;
  try { u = new URL(raw); } catch { return null; }
  if (!/^https?:$/.test(u.protocol)) return null;
  const h = u.hostname.toLowerCase().replace(/^www\.|^m\./, "");
  if (h === "youtube.com" || h === "music.youtube.com") {
    const v = u.searchParams.get("v");
    if (u.pathname === "/watch" && /^[\w-]{11}$/.test(v || "")) return "https://www.youtube.com/watch?v=" + v;
    const m = u.pathname.match(/^\/(shorts|live|embed)\/([\w-]{11})/);
    if (m) return "https://www.youtube.com/" + m[1] + "/" + m[2];
    return null;
  }
  if (h === "youtu.be") return /^\/[\w-]{11}$/.test(u.pathname) ? "https://youtu.be" + u.pathname : null;
  if (h === "twitch.tv") return /^\/(videos\/\d{6,}|[\w]+\/clip\/[\w-]+)$/.test(u.pathname) ? "https://www.twitch.tv" + u.pathname : null;
  if (h === "clips.twitch.tv") return /^\/[\w-]{6,}$/.test(u.pathname) ? "https://clips.twitch.tv" + u.pathname : null;
  if (h === "kick.com") return /^\/[\w-]+\/(videos?|clips?)\/[\w-]{6,}/.test(u.pathname) ? "https://kick.com" + u.pathname : null;
  return null;
}

// Calls ViralCut. Never throws: {ok, status, data, offline}. status 401 means "not connected (any more)".
async function vcCall(path, body) {
  const saved = await chrome.storage.local.get(["server", "token"]);
  const server = vcServer(saved.server);
  if (!server) return { ok: false, status: 0, data: { detail: "The address must be this computer." } };
  try {
    const r = await fetch(server + path, { method: "POST", headers: { "Content-Type": "application/json", "X-Token": saved.token || "" }, body: JSON.stringify(body || {}) });
    const data = await r.json().catch(() => ({}));
    return { ok: r.ok, status: r.status, data };
  } catch {
    return { ok: false, status: 0, offline: true, data: { detail: "ViralCut is not running." } };
  }
}

// Open ViralCut in a tab that already shows it, or a new one.
async function vcOpen(path) {
  const saved = await chrome.storage.local.get(["server"]);
  const server = vcServer(saved.server) || VC_DEFAULT_SERVER;
  const tabs = await chrome.tabs.query({ url: [server + "/*"] });
  if (tabs.length) {
    await chrome.tabs.update(tabs[0].id, { active: true, url: path ? server + path : undefined });
    await chrome.windows.update(tabs[0].windowId, { focused: true });
  } else await chrome.tabs.create({ url: server + (path || "/app") });
}
