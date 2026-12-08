"""
خادم محلي صغير (127.0.0.1 فقط) يستقبل الروابط من إضافة المتصفح.
الحماية: يرفض أي طلب بدون الترويسة X-TurboDM، وصفحات الويب العادية لا تستطيع
إرسال ترويسة مخصصة بدون موافقة CORS (ونحن لا نوافق)، أما الإضافة فمسموح لها.
"""
from __future__ import annotations

import json
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.0"


LOG_PATH = None


def _log(msg: str):
    if not LOG_PATH:
        return
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 512 * 1024:
            os.replace(LOG_PATH, LOG_PATH + ".old")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


class _Handler(BaseHTTPRequestHandler):
    callback = None   # تُضبط من BrowserBridge

    def log_message(self, *a):
        pass

    def handle_error_safe(self, e):
        _log("ERROR " + "".join(traceback.format_exception(e))[-1500:])

    def _send(self, code: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        ok = self.headers.get("X-TurboDM") == "1"
        if not ok:
            _log(f"rejected {self.command} {self.path} (no X-TurboDM header)")
        return ok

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
            _log(f"POST /add ok={ok} url={str(items[0].get('url', ''))[:120] if items else ''}")
            self._send(200, {"accepted": ok})
        except Exception as e:
            self.handle_error_safe(e)
            try:
                self._send(400, {"error": f"{type(e).__name__}: {e}"[:200]})
            except Exception:
                pass


class BrowserBridge:
    def __init__(self, port: int, callback):
        self.port = port
        _Handler.callback = callback
        self.httpd: ThreadingHTTPServer | None = None

    def start(self) -> bool:
        global LOG_PATH
        try:
            from .manager import app_data_dir
            LOG_PATH = os.path.join(app_data_dir(), "bridge.log")
        except Exception:
            pass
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
