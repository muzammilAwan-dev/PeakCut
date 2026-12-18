// Keeps ViralCut's copy of the YouTube sign-in fresh (only when you switched sharing on in the popup), and adds the
// right-click menu: "Add to ViralCut" on a video page or a video link.
importScripts("sync.js");

function plan() {
  chrome.alarms.create("vc-sync", { periodInMinutes: 30 });
  const sites = ["https://*.youtube.com/*", "https://youtu.be/*", "https://*.twitch.tv/*", "https://kick.com/*", "https://*.kick.com/*"];
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "vc-add", title: "Clip this video with ViralCut", contexts: ["page", "video"], documentUrlPatterns: sites });
    chrome.contextMenus.create({ id: "vc-add-link", title: "Clip this video with ViralCut", contexts: ["link"], targetUrlPatterns: sites });
  });
}
chrome.runtime.onInstalled.addListener(plan);
chrome.runtime.onStartup.addListener(() => { plan(); vcSendYouTubeCookies(); });
chrome.alarms.onAlarm.addListener(a => { if (a.name === "vc-sync") vcSendYouTubeCookies(); });

function flash(text, color) {
  chrome.action.setBadgeBackgroundColor({ color });
  chrome.action.setBadgeText({ text });
  setTimeout(() => chrome.action.setBadgeText({ text: "" }), 3500);
}

// Right-click: the video is sent to ViralCut's Home box (you choose the options there), and ViralCut comes to the front.
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = vcVideoUrl(info.linkUrl || info.pageUrl || (tab && tab.url) || "");
  if (!url) return flash("?", "#C0392B");
  const r = await vcCall("/api/ext/clip", { url, title: (tab && tab.title) || "", mode: "inbox" });
  if (r.ok) { flash("OK", "#1E8A4C"); vcOpen("/app"); } else flash("!", "#C0392B");
});
