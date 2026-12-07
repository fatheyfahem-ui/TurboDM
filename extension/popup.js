const DEFAULTS = { enabled: true, port: 9614, exts: "", minSizeMB: 0, videoButton: true };
const $ = id => document.getElementById(id);

async function load() {
  const c = await chrome.storage.local.get(DEFAULTS);
  const bg = { exts: "zip rar 7z iso exe msi apk pdf mp3 mp4 mkv avi mov docx xlsx pptx tar gz flac wav m4a webm" };
  $("enabled").checked = c.enabled;
  $("videoButton").checked = c.videoButton;
  $("exts").value = c.exts || bg.exts;
  $("minSize").value = c.minSizeMB;
  $("port").value = c.port;
  try {
    const r = await fetch(`http://127.0.0.1:${c.port}/ping`, { headers: { "X-TurboDM": "1" } });
    $("status").textContent = r.ok ? "🟢 البرنامج متصل" : "🔴 البرنامج غير متصل";
  } catch (e) {
    $("status").textContent = "🔴 البرنامج غير مفتوح — التحميلات ستتم عبر المتصفح";
  }
}

$("enabled").addEventListener("change", () => chrome.storage.local.set({ enabled: $("enabled").checked }));
$("videoButton").addEventListener("change", () => chrome.storage.local.set({ videoButton: $("videoButton").checked }));
$("save").addEventListener("click", async () => {
  await chrome.storage.local.set({
    enabled: $("enabled").checked,
    exts: $("exts").value.trim().toLowerCase(),
    minSizeMB: Number($("minSize").value) || 0,
    port: Number($("port").value) || 9614
  });
  $("save").textContent = "✔ تم الحفظ";
  setTimeout(() => ($("save").textContent = "حفظ"), 1200);
  load();
});
load();

$("video").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/i.test(tab.url || "")) { $("video").textContent = "هذه الصفحة غير مدعومة"; return; }
  const ok = await chrome.runtime.sendMessage({ type: "page-video", url: tab.url });
  $("video").textContent = ok ? "✔ تم الإرسال إلى TurboDM" : "✘ تعذّر الإرسال";
});
