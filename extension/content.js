// TurboDM: زر "تحميل هذا الفيديو" يظهر فوق أي فيديو في الصفحة (مثل IDM)
(() => {
  if (window.__turboDmInjected) return;
  window.__turboDmInjected = true;

  const MIN_W = 220, MIN_H = 120;
  let enabled = true;
  try {
    chrome.storage.local.get({ videoButton: true }, c => { enabled = c.videoButton; });
    chrome.storage.onChanged.addListener(ch => {
      if (ch.videoButton) { enabled = ch.videoButton.newValue; if (!enabled) hide(); }
    });
  } catch (e) {}

  // الزر داخل Shadow DOM حتى لا تؤثر عليه تنسيقات الموقع
  const host = document.createElement("div");
  host.style.cssText = "all:initial;position:fixed;z-index:2147483647;display:none;top:0;left:0;";
  const root = host.attachShadow({ mode: "closed" });
  // بناء الزر بدون innerHTML: يوتيوب يفرض Trusted Types ويمنع innerHTML
  const el = (tag, attrs = {}, text) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text) e.textContent = text;
    return e;
  };
  const style = el("style");
  style.textContent = `
      button{all:unset;display:flex;align-items:center;gap:6px;cursor:pointer;
        font:600 13px "Segoe UI",Tahoma,sans-serif;color:#fff;direction:rtl;
        background:linear-gradient(#3a95ff,#0f5bb5);padding:6px 11px;border-radius:8px;
        box-shadow:0 2px 8px rgba(0,0,0,.35);opacity:.93;transition:opacity .15s,transform .15s}
      button:hover{opacity:1;transform:scale(1.04)}
      svg{width:15px;height:15px}
      .x{margin-inline-start:4px;opacity:.7;font-weight:400;padding:0 3px}
      .x:hover{opacity:1}`;
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "#fff");
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", "M10 3h4v8h4l-6 7-6-7h4z");
  const bar = document.createElementNS(NS, "rect");
  for (const [k, v] of Object.entries({ x: 5, y: 19.5, width: 14, height: 2, rx: 1 })) bar.setAttribute(k, v);
  svg.append(path, bar);
  const btnEl = el("button", { id: "b", title: "TurboDM" });
  btnEl.append(svg, el("span", { id: "t" }, "تحميل هذا الفيديو"), el("span", { class: "x", id: "x", title: "إخفاء" }, "✕"));
  root.append(style, btnEl);
  const btn = root.getElementById("b");
  const label = root.getElementById("t");
  (document.documentElement || document.body).appendChild(host);

  // في وضع ملء الشاشة لا يظهر إلا ما بداخل العنصر المكبَّر → ننقل الزر داخله
  document.addEventListener("fullscreenchange", () => {
    const fs = document.fullscreenElement;
    const parent = fs && fs.tagName !== "VIDEO" ? fs : (document.documentElement || document.body);
    if (host.parentNode !== parent) parent.appendChild(host);
  }, true);

  let current = null, hideTimer = null;
  const dismissed = new WeakSet();

  function videoSrc(v) {
    const s = v.currentSrc || v.src || (v.querySelector("source") || {}).src || "";
    return /^https?:/i.test(s) ? s : "";
  }

  function place(v) {
    const r = v.getBoundingClientRect();
    if (r.width < MIN_W || r.height < MIN_H || r.bottom < 0 || r.top > innerHeight) return hide();
    host.style.display = "block";
    const bw = host.offsetWidth || 150;
    host.style.top = Math.max(4, r.top + 10) + "px";
    host.style.left = Math.min(innerWidth - bw - 8, Math.max(4, r.right - bw - 10)) + "px";
  }

  function show(v) {
    if (!enabled || dismissed.has(v)) return;
    if (!host.isConnected) (document.fullscreenElement || document.documentElement).appendChild(host);
    clearTimeout(hideTimer);
    current = v;
    label.textContent = "تحميل هذا الفيديو";
    place(v);
  }

  function hide() { host.style.display = "none"; current = null; }
  function hideSoon() { clearTimeout(hideTimer); hideTimer = setTimeout(hide, 2500); }

  // نراقب حركة الماوس فوق أي فيديو (حتى لو مغطى بطبقات تحكم الموقع)
  document.addEventListener("mousemove", e => {
    if (!enabled) return;
    const vids = document.getElementsByTagName("video");
    for (const v of vids) {
      const r = v.getBoundingClientRect();
      if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
        if (current !== v) show(v); else { clearTimeout(hideTimer); place(v); }
        return;
      }
    }
    if (current) hideSoon();
  }, { passive: true, capture: true });

  addEventListener("scroll", () => current && place(current), { passive: true, capture: true });
  addEventListener("resize", () => current && place(current), { passive: true });
  host.addEventListener("mouseenter", () => clearTimeout(hideTimer));

  root.getElementById("x").addEventListener("click", e => {
    e.stopPropagation();
    if (current) dismissed.add(current);
    hide();
  });

  btn.addEventListener("click", async e => {
    e.preventDefault(); e.stopPropagation();
    if (!current) return;
    label.textContent = "جاري الإرسال...";
    const done = text => {
      label.textContent = text;
      setTimeout(() => current && (label.textContent = "تحميل هذا الفيديو"), 6000);
    };
    let port, acked = false, finished = false;
    try {
      port = chrome.runtime.connect({ name: "tdm-video" });
    } catch (err) {
      return done("✘ الإضافة اتحدثت — أعد تحميل الصفحة (F5)");
    }
    const timer = setTimeout(() => {
      if (!finished) { finished = true; try { port.disconnect(); } catch (e) {} done(acked ? "✘ البرنامج لم يرد" : "✘ الإضافة لا تستجيب — أعد تشغيل Chrome"); }
    }, 15000);
    port.onMessage.addListener(m => {
      if (m.stage === "ack") { acked = true; return; }
      if (m.stage === "done" && !finished) {
        finished = true; clearTimeout(timer);
        try { port.disconnect(); } catch (e) {}
        done(m.ok ? "✔ أُرسل إلى TurboDM" : (m.msg || "✘ تعذّر الإرسال"));
      }
    });
    port.onDisconnect.addListener(() => {
      if (finished) return;
      finished = true; clearTimeout(timer);
      const why = (chrome.runtime.lastError && chrome.runtime.lastError.message) || "";
      done("✘ انقطع الاتصال بالإضافة" + (why ? ": " + why.slice(0, 50) : " — أعد تحميل الصفحة"));
    });
    port.postMessage({ type: "video-button", pageUrl: location.href, src: videoSrc(current), title: document.title });

  });
})();
