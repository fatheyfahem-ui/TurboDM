"""
خادم محلي صغير (127.0.0.1 فقط) يستقبل الروابط من إضافة المتصفح.
الحماية: يرفض أي طلب بدون الترويسة X-TurboDM، وصفحات الويب العادية لا تستطيع
إرسال ترويسة مخصصة بدون موافقة CORS (ونحن لا نوافق)، أما الإضافة فمسموح لها.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.0"


class _Handler(BaseHTTPRequestHandler):
    callback = None   # تُضبط من BrowserBridge

    def log_message(self, *a):
        pass

    def _send(self, code: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        return self.headers.get("X-TurboDM") == "1"

    def do_OPTIONS(self):          # لا نسمح بـ CORS لصفحات الويب
        self.send_response(403)
        self.end_headers()

    def do_GET(self):
        if self.path == "/ping" and self._authorized():
            return self._send(200, {"app": "TurboDM", "version": VERSION})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/add" or not self._authorized():
            return self._send(403, {"error": "forbidden"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > 2_000_000:
                return self._send(413, {"error": "too large"})
            data = json.loads(self.rfile.read(n) or b"{}")
            items = data if isinstance(data, list) else [data]
            ok = 0
            for d in items:
                url = str(d.get("url", ""))
                if not url.lower().startswith(("http://", "https://")):
                    continue
                if _Handler.callback:
                    _Handler.callback({
                        "url": url,
                        "filename": str(d.get("filename") or ""),
                        "referrer": str(d.get("referrer") or ""),
                        "cookies": str(d.get("cookies") or ""),
                        "userAgent": str(d.get("userAgent") or ""),
                        "size": int(d.get("size") or -1),
                    })
                    ok += 1
            self._send(200, {"accepted": ok})
        except Exception as e:
            self._send(400, {"error": str(e)})


class BrowserBridge:
    def __init__(self, port: int, callback):
        self.port = port
        _Handler.callback = callback
        self.httpd: ThreadingHTTPServer | None = None

    def start(self) -> bool:
        try:
            self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), _Handler)
        except OSError:
            return False
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return True

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
