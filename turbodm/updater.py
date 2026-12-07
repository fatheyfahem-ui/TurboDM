"""
التحديث التلقائي للبرنامج من GitHub Releases.

طريقة النشر (مرة لكل إصدار):
  1) غيّر __version__ في turbodm/__init__.py
  2) شغّل make_release.bat → ينتج ملفين في مجلد release:
       TurboDM-<ver>-src.zip  (لمن يشغّل بـ run.bat)
       TurboDM-<ver>-win.zip  (لمن يستخدم نسخة exe)
  3) على GitHub: Releases ← Draft a new release ← tag مثل v1.3.0 ← ارفع الملفين ← Publish
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import zipfile

import requests

from . import __version__

API = "https://api.github.com/repos/{repo}/releases/latest"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> str:
    if is_frozen():
        return os.path.dirname(sys.executable)
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def parse_version(v: str) -> tuple:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:4]) or (0,)


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


class UpdateInfo:
    def __init__(self, version: str, notes: str, url: str, size: int, page: str):
        self.version, self.notes, self.url, self.size, self.page = version, notes, url, size, page


def normalize_repo(repo: str) -> str:
    repo = (repo or "").strip().rstrip("/")
    m = re.search(r"github\.com/([^/]+/[^/]+)", repo)
    if m:
        repo = m.group(1)
    return repo.removesuffix(".git")


def check(repo: str, timeout: int = 15) -> UpdateInfo | None:
    """يرجع معلومات التحديث لو فيه نسخة أحدث، أو None. يرمي استثناء عند خطأ الشبكة."""
    repo = normalize_repo(repo)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("اكتب اسم المستودع بالشكل: username/TurboDM")
    r = requests.get(API.format(repo=repo), timeout=timeout,
                     headers={"Accept": "application/vnd.github+json", "User-Agent": "TurboDM"})
    if r.status_code == 404:
        raise RuntimeError("لا يوجد إصدار منشور (Release) في هذا المستودع بعد")
    r.raise_for_status()
    d = r.json()
    ver = d.get("tag_name") or d.get("name") or ""
    if not is_newer(ver):
        return None
    assets = [a for a in d.get("assets", []) if a.get("name", "").lower().endswith(".zip")]
    want = "-win" if is_frozen() else "-src"
    asset = next((a for a in assets if want in a["name"].lower()), None) or (assets[0] if assets else None)
    if not asset:
        raise RuntimeError(f"الإصدار {ver} لا يحتوي ملف zip للتحديث")
    return UpdateInfo(ver.lstrip("vV"), d.get("body") or "", asset["browser_download_url"],
                      asset.get("size", -1), d.get("html_url", ""))


def download_target(info: UpdateInfo) -> str:
    d = os.path.join(tempfile.gettempdir(), "TurboDM-update")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"TurboDM-{info.version}.zip")


def prepare_and_launch(zip_path: str) -> None:
    """
    يفك الملف، ويكتب سكربت ينتظر إغلاق البرنامج ثم ينسخ الملفات الجديدة ويعيد تشغيله.
    بعد استدعائها يجب إغلاق البرنامج فوراً.
    """
    if not zipfile.is_zipfile(zip_path):
        raise RuntimeError("ملف التحديث تالف")
    base = os.path.dirname(zip_path)
    out = os.path.join(base, "extracted")
    if os.path.isdir(out):
        import shutil
        shutil.rmtree(out, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        for n in z.namelist():   # حماية من مسارات خبيثة داخل الـ zip
            if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/"):
                raise RuntimeError("ملف التحديث يحتوي مسارات غير آمنة")
        z.extractall(out)
    src = out
    entries = os.listdir(out)
    if len(entries) == 1 and os.path.isdir(os.path.join(out, entries[0])):
        src = os.path.join(out, entries[0])          # مجلد رئيسي واحد داخل الـ zip
    must = "TurboDM.exe" if is_frozen() else "main.py"
    if not os.path.exists(os.path.join(src, must)):
        raise RuntimeError(f"ملف التحديث لا يحتوي {must} — ربما رفعت النوع الخطأ (src/win)")

    dest = app_dir()
    relaunch = f'"{sys.executable}"' if is_frozen() else f'"{os.path.join(dest, "run.bat")}"'
    bat = os.path.join(base, "apply_update.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write(f"""@echo off
chcp 65001 >nul
title TurboDM - جاري التحديث
echo جاري تحديث TurboDM... لا تغلق هذه النافذة
:wait
tasklist /FI "PID eq {os.getpid()}" 2>nul | find "{os.getpid()}" >nul && (timeout /t 1 /nobreak >nul & goto wait)
robocopy "{src}" "{dest}" /E /XD .venv build dist /NFL /NDL /NJH /NJS /NP >nul
start "" {relaunch}
exit
""")
    subprocess.Popen(["cmd", "/c", bat], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                     close_fds=True)
