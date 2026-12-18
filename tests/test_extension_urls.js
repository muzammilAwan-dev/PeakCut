// Which pages the extension treats as a video (run by tests/test_extension_ui.py with node). No network.
const fs = require("fs");
eval(fs.readFileSync("extension/sync.js", "utf8") + "; globalThis.vcVideoUrl = vcVideoUrl;");
const cases = [
  ["https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1&t=90s&si=abc", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"],
  ["https://m.youtube.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"],
  ["https://www.youtube.com/shorts/abcdefghijk", "https://www.youtube.com/shorts/abcdefghijk"],
  ["https://www.youtube.com/live/abcdefghijk?feature=share", "https://www.youtube.com/live/abcdefghijk"],
  ["https://youtu.be/dQw4w9WgXcQ?t=5", "https://youtu.be/dQw4w9WgXcQ"],
  ["https://www.youtube.com/", null], ["https://www.youtube.com/@somebody", null], ["https://www.youtube.com/results?search_query=x", null],
  ["https://www.youtube.com/playlist?list=PL1", null], ["https://www.youtube.com/watch?v=short", null],
  ["https://www.twitch.tv/videos/123456789", "https://www.twitch.tv/videos/123456789"], ["https://www.twitch.tv/somechannel", null],
  ["https://www.twitch.tv/somechannel/clip/Funny-Slug", "https://www.twitch.tv/somechannel/clip/Funny-Slug"],
  ["https://clips.twitch.tv/FunnySlugName", "https://clips.twitch.tv/FunnySlugName"], ["https://www.twitch.tv/directory", null],
  ["https://kick.com/someone/videos/abc-123-def", "https://kick.com/someone/videos/abc-123-def"], ["https://kick.com/someone", null],
  ["https://evil.example/watch?v=dQw4w9WgXcQ", null], ["https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ", null],
  ["javascript:alert(1)", null], ["file:///etc/passwd", null], ["chrome://extensions", null], ["", null], ["not a url", null],
];
let bad = 0;
for (const [i, want] of cases) { const got = vcVideoUrl(i); if (got !== want) { bad++; console.log("FAIL", i, "->", got, "wanted", want); } }
console.log(bad ? `${bad} FAILED` : "ALL PASSED");
process.exit(bad ? 1 : 0);
