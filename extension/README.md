# Clip this (browser extension)

Clip the video you are watching with your own ViralCut, without leaving the page.

**Set up (once)**
1. Open `chrome://extensions` (`edge://extensions`), switch on Developer mode, choose Load unpacked, pick this folder.
2. In ViralCut: Settings, Browser extension, press **Connect**. It shows 6 digits (valid for 2 minutes).
3. Click the extension and type the 6 digits. That is all (the long key under "Advanced" still works).

**Use**
- On a YouTube, Twitch or Kick video page, click the extension (or press Alt+Shift+C). It shows the video (picture, title, length) and the main options: number of clips, length, spoken language, quality, type of video. Your choices are remembered.
- **Make clips now** starts it with those options. **Choose more options in ViralCut** sends the video to the Home box in ViralCut (nothing starts until you press Make clips there).
- "Only from here on" appears when you are well into the video, and clips only the rest of it.
- Right-click a video page or a video link, choose **Clip this video with ViralCut**: it goes to the Home box.
- The popup also shows your latest videos and whether ViralCut is running. If it is not, it says to start `ViralCut.bat`.

**Privacy.** It only talks to ViralCut on this computer (127.0.0.1 or localhost). It sends the cleaned video address (no playlist or time parts), the page title and the options you see. Permissions: the active tab (when you click), storage, a timer, the right-click menu, and reading the video's play position on that tab.

**YouTube sign-in (optional).** If YouTube says "Sign in to confirm you are not a bot", tick the box under Settings in the popup. The browser then asks to read YouTube
cookies (only YouTube), and the extension sends them to ViralCut on this computer every 30 minutes. ViralCut keeps them in `data/youtube-cookies.txt`
and uses them only after YouTube refuses, and only if Settings, YouTube access is on. This works with Chrome, Edge and Brave, whose saved cookies other programs cannot read.
Use a spare Google account. Press Forget in ViralCut (or untick the box) to remove them.
