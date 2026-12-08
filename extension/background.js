// TurboDM browser bridge (Manifest V3)
const DEFAULTS = {
  enabled: true,
  port: 9614,
  exts: "zip rar 7z iso exe msi apk pdf mp3 mp4 mkv avi mov docx xlsx pptx tar gz flac wav m4a webm",
  minSizeMB: 0
};

async function cfg() {
  return Object.assign({}, DEFAULTS, await chrome.storage.local.get(DEFAULTS));
}

function base(port) { return `http://127.0.0.1:${port}`; }

async function appAlive(port) {
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), 800);
    const r = await fetch(base(port) + "/ping", { headers: { "X-TurboDM": "1" }, signal: ctl.signal });
    clearTimeout(t);
    return r.ok;
  } catch (e) { return false; }
}

async function cookiesFor(url) {
  try {
    const list = await chrome.cookies.getAll({ url });
    return list.map(c => `${c.name}=${c.value}`).join("; ");
  } catch (e) { return ""; }
}

const MEDIA_HOSTS = /(^|\.)(youtube\.com|youtu\.be|facebook\.com|instagram\.com|tiktok\.com|x\.com|twitter\.com|vimeo\.com|dailymotion\.com)$/i;

// يرجع {ok, why} بدل true/false حتى نعرف سبب الفشل بالضبط
async function postToApp(port, { url, filename = "", referrer = "", size = -1 }) {
  let host = "";
  try { host = new URL(url).hostname; } catch (e) {}
  const body = {
    url, filename, referrer, size,
    // مواقع الفيديو لا تحتاج كوكيز (والبرنامج يستخرج الفيديو بنفسه)
    cookies: MEDIA_HOSTS.test(host) ? "" : await cookiesFor(url),
    userAgent: navigator.userAgent
  };
  try {
    const r = await fetch(base(port) + "/add", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-TurboDM": "1" },
      body: JSON.stringify(body)
    });
    if (r.ok) return { ok: true };
    let detail = "";
    try { detail = (await r.json()).error || ""; } catch (e) {}
    return { ok: false, why: `HTTP ${r.status} ${detail}`.trim() };
  } catch (e) {
    return { ok: false, why: String(e && e.message || e) };
  }
}

async function sendToApp(port, info) {
  const res = await postToApp(port, info);
  if (!res.ok) console.warn("TurboDM:", res.why);
  return res.ok;
}

function extOf(name) {
  const clean = (name || "").split(/[?#]/)[0];
  const last = clean.split(/[\\/]/).pop();
  return last.includes(".") ? last.split(".").pop().toLowerCase() : "";
}

function notify(msg) {
  chrome.notifications.create({ type: "basic", iconUrl: "icons/48.png", title: "TurboDM", message: msg });
}

// ---------- التقاط التحميلات تلقائياً
chrome.downloads.onDeterminingFilename.addListener((item, suggest) => {
  (async () => {
    const c = await cfg();
    const url = item.finalUrl || item.url;
    if (!c.enabled || !/^https?:/i.test(url)) return suggest();
    const exts = c.exts.split(/[\s,]+/).filter(Boolean);
    const ext = extOf(item.filename) || extOf(url);
    const bigEnough = c.minSizeMB <= 0 || (item.fileSize > 0 && item.fileSize >= c.minSizeMB * 1048576);
    if (!exts.includes(ext) || !bigEnough) return suggest();
    if (!(await appAlive(c.port))) return suggest();   // البرنامج مغلق → المتصفح يكمل عادي

    try {
      await chrome.downloads.cancel(item.id);
      await chrome.downloads.erase({ id: item.id });
    } catch (e) {}
    const ok = await sendToApp(c.port, {
      url, filename: item.filename.split(/[\\/]/).pop(),
      referrer: item.referrer || "", size: item.fileSize || item.totalBytes || -1
    }).catch(() => false);
    if (!ok) notify("تعذّر إرسال الرابط إلى TurboDM");
    try { suggest(); } catch (e) {}
  })();
  return true; // suggest سيُستدعى بشكل غير متزامن
});

// ---------- قائمة الزر الأيمن
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "tdm-link", title: "تحميل بواسطة TurboDM", contexts: ["link"] });
  chrome.contextMenus.create({ id: "tdm-media", title: "تحميل هذا الملف بواسطة TurboDM", contexts: ["image", "video", "audio"] });
  chrome.contextMenus.create({ id: "tdm-page", title: "تحميل فيديو هذه الصفحة بواسطة TurboDM", contexts: ["page", "frame"] });
});

// يُستدعى من الـ popup أيضاً
async function sendPageVideo(pageUrl) {
  const c = await cfg();
  if (!(await appAlive(c.port))) { notify("برنامج TurboDM غير مفتوح. شغّله ثم حاول مرة أخرى."); return false; }
  return sendToApp(c.port, { url: pageUrl, referrer: pageUrl }).catch(() => false);
}

async function handleVideoButton(msg) {
  const c = await cfg();
  if (!(await appAlive(c.port))) return { ok: false, msg: "✘ افتح برنامج TurboDM أولاً" };
  // فيديو مباشر (mp4...) → نرسل رابطه. فيديو blob (يوتيوب وغيره) → نرسل الصفحة ليستخرجه البرنامج
  const direct = msg.src && /^https?:/i.test(msg.src) && !/googlevideo\.com|fbcdn\.net|cdninstagram/i.test(msg.src);
  const res = await postToApp(c.port, {
    url: direct ? msg.src : msg.pageUrl,
    referrer: msg.pageUrl
  });
  return res.ok ? { ok: true } : { ok: false, msg: "✘ " + (res.why || "تعذّر الإرسال").slice(0, 60) };
}

// اتصال دائم (port) بدل sendMessage: يبقي الـ service worker مستيقظاً لحين انتهاء الإرسال
// ويرجع سبب أي فشل بدقة
chrome.runtime.onConnect.addListener(port => {
  if (port.name !== "tdm-video") return;
  port.onMessage.addListener(async msg => {
    const post = m => { try { port.postMessage(m); } catch (e) {} };
    post({ stage: "ack" });
    let res;
    try {
      res = await handleVideoButton(msg);
    } catch (e) {
      res = { ok: false, msg: "✘ خطأ في الإضافة: " + String(e && e.message || e).slice(0, 60) };
    }
    post({ stage: "done", ...res });
  });
});

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === "page-video") { sendPageVideo(msg.url).then(reply); return true; }
  if (msg && msg.type === "video-button") { handleVideoButton(msg).then(reply); return true; }
});

chrome.contextMenus.onClicked.addListener(async (info) => {
  const c = await cfg();
  let url = info.linkUrl || info.srcUrl;
  // فيديو يوتيوب وأمثاله يكون blob: → نرسل رابط الصفحة والبرنامج يستخرج الفيديو
  if (info.menuItemId === "tdm-page" || !url || /^blob:/i.test(url)) url = info.pageUrl;
  if (!url || !/^https?:/i.test(url)) return notify("هذا الرابط لا يمكن تحميله (ليس http/https)");
  if (!(await appAlive(c.port))) return notify("برنامج TurboDM غير مفتوح. شغّله ثم حاول مرة أخرى.");
  sendToApp(c.port, { url, referrer: info.pageUrl || "" }).catch(() => notify("تعذّر الإرسال"));
});
