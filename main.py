"""TurboDM — مدير تحميل شبيه بـ Internet Download Manager"""
import os
import sys

# نسخة exe بدون نافذة أوامر: stdout/stderr غير موجودين، وأي مكتبة تكتب فيهم تنهار
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from turbodm.ui import run  # noqa: E402

if __name__ == "__main__":
    run()
