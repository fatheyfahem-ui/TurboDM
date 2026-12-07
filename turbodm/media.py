"""
تحميل الفيديو من مواقع البث (يوتيوب، فيسبوك، تيك توك، إنستجرام، X، فيميو...) عبر yt-dlp.
يوفر نفس واجهة SegmentedDownload حتى يتعامل معه المدير والواجهة بنفس الطريقة.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse

from .engine import DownloadStatus, GLOBAL_LIMITER, safe_filename

try:
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled
    HAVE_YTDLP = True
except Exception:          # المكتبة غير مثبتة
    yt_dlp = None
    HAVE_YTDLP = False

    class DownloadCancelled(Exception):
        pass


MEDIA_DOMAINS = (
    "youtube.com", "youtu.be", "youtube-nocookie.com", "facebook.com", "fb.watch",
    "instagram.com", "tiktok.com", "twitter.com", "x.com", "vimeo.com", "dailymotion.com",
    "soundcloud.com", "twitch.tv", "reddit.com", "v.redd.it", "bilibili.com", "rumble.com",
    "streamable.com", "ok.ru", "vk.com", "linkedin.com", "pinterest.com", "snapchat.com",
)


def is_media_url(url: str) -> bool:
    try:
        host = urllib.parse.urlparse(url).hostname or ""
    except Exception:
        return False
    host = host.lower()
    path = urllib.parse.urlparse(url).path.lower()
    if path.endswith((".m3u8", ".mpd")):       # بث HLS / DASH مباشر
        return True
    return any(host == d or host.endswith("." + d) for d in MEDIA_DOMAINS)


# ---------------------------------------------------------------- external tools
def ffmpeg_path() -> str | None:
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg   # يحتوي ffmpeg جاهز داخل الحزمة
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def deno_path() -> str | None:
    """يبحث عن Deno (مطلوب من yt-dlp لدعم يوتيوب الكامل)."""
    p = shutil.which("deno")
    if p:
        return p
    home = os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    for c in (os.path.join(home, ".deno", "bin", "deno.exe"),
              os.path.join(local, "Microsoft", "WinGet", "Links", "deno.exe"),
              os.path.join(home, ".deno", "bin", "deno")):
        if os.path.exists(c):
            return c
    for c in glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "DenoLand.Deno*", "deno.exe")):
        return c
    return None


def js_runtimes() -> dict:
    rt = {}
    d = deno_path()
    if d:
        rt["deno"] = {"path": d}
    n = shutil.which("node")
    if n:
        rt["node"] = {"path": n}
    return rt or {"deno": {}}


def install_deno_command() -> list[str]:
    return ["winget", "install", "--id", "DenoLand.Deno", "-e",
            "--accept-source-agreements", "--accept-package-agreements"]


def update_ytdlp() -> tuple[bool, str]:
    """تحديث yt-dlp (يوتيوب يتغير باستمرار). يعمل فقط عند التشغيل من Python وليس exe."""
    if getattr(sys, "frozen", False):
        return False, "النسخة exe: أعد البناء بـ build.bat لتحديث محرك الفيديو."
    try:
        out = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"],
                             capture_output=True, text=True, timeout=300,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ok = out.returncode == 0
        changed = "Successfully installed" in out.stdout and "yt-dlp" in out.stdout.split("Successfully installed")[-1]
        if not ok:
            return False, out.stderr[-500:]
        return True, "تم التحديث. أعد تشغيل البرنامج لاستخدام النسخة الجديدة." if changed else "محرك الفيديو محدّث بالفعل (أحدث نسخة)."

    except Exception as e:
        return False, str(e)


# ---------------------------------------------------------------- quality presets
QUALITIES = [
    ("best", "أفضل جودة متاحة"),
    ("2160", "4K (2160p)"),
    ("1440", "1440p"),
    ("1080", "1080p Full HD"),
    ("720", "720p HD"),
    ("480", "480p"),
    ("360", "360p"),
    ("mp3", "صوت فقط MP3"),
    ("m4a", "صوت فقط M4A (بدون تحويل)"),
]


def format_selector(q: str, have_ffmpeg: bool) -> str:
    if q == "mp3" or q == "m4a":
        return "bestaudio[ext=m4a]/bestaudio/best"
    h = "" if q == "best" else f"[height<={q}]"
    if have_ffmpeg:
        return (f"bestvideo{h}[ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo{h}+bestaudio/best{h}/best")
    return f"best{h}[ext=mp4]/best{h}/best"   # بدون ffmpeg: ملف واحد جاهز (غالباً حتى 720p)


def _base_opts() -> dict:
    o = {"quiet": True, "no_warnings": True, "noprogress": True,
         "js_runtimes": js_runtimes(), "socket_timeout": 30, "retries": 10,
         "fragment_retries": 10}
    ff = ffmpeg_path()
    if ff:
        o["ffmpeg_location"] = ff
    return o


# ---------------------------------------------------------------- probe
class MediaInfo:
    def __init__(self, info: dict):
        self.raw = info
        self.is_playlist = info.get("_type") == "playlist"
        self.title = info.get("title") or "video"
        self.entries = []
        if self.is_playlist:
            for e in info.get("entries") or []:
                if not e:
                    continue
                url = e.get("webpage_url") or e.get("url")
                if url and not url.startswith("http") and e.get("ie_key") == "Youtube":
                    url = "https://www.youtube.com/watch?v=" + url
                self.entries.append({"url": url, "title": e.get("title") or url})
        self.duration = info.get("duration") or 0
        self.uploader = info.get("uploader") or info.get("channel") or ""
        self.thumbnail = info.get("thumbnail") or ""
        heights = sorted({f.get("height") for f in info.get("formats") or [] if f.get("height")}, reverse=True)
        self.heights = heights

    def estimate_size(self, q: str) -> int:
        """تقدير الحجم للجودة المختارة."""
        fmts = self.raw.get("formats") or []
        def fs(f):
            return f.get("filesize") or f.get("filesize_approx") or 0
        audio = [f for f in fmts if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
        best_a = max(audio, key=lambda f: f.get("abr") or 0, default=None)
        if q in ("mp3", "m4a"):
            return fs(best_a) if best_a else -1
        lim = 10 ** 6 if q == "best" else int(q)
        video = [f for f in fmts if f.get("vcodec") not in (None, "none") and (f.get("height") or 0) <= lim]
        if not video:
            return -1
        best_v = max(video, key=lambda f: ((f.get("height") or 0), f.get("tbr") or 0))
        total = fs(best_v)
        if best_v.get("acodec") in (None, "none") and best_a:
            total += fs(best_a)
        return total or -1


def probe_media(url: str, playlist: bool = True) -> MediaInfo:
    if not HAVE_YTDLP:
        raise RuntimeError("مكتبة yt-dlp غير مثبتة")
    opts = _base_opts()
    opts.update({"skip_download": True, "extract_flat": "in_playlist" if playlist else False,
                 "noplaylist": not playlist})
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return MediaInfo(ydl.sanitize_info(info))


# ---------------------------------------------------------------- download
class MediaDownload:
    """نفس واجهة SegmentedDownload."""

    def __init__(self, url: str, target_path: str, quality: str = "best", connections: int = 8,
                 headers: dict | None = None, on_finish=None):
        self.url = url
        self.target = target_path                    # المسار النهائي (.mp4 / .mp3 / .m4a)
        self.stem = os.path.splitext(target_path)[0]
        self.quality = quality
        self.connections = connections
        self.headers = headers or {}
        self.on_finish = on_finish
        self.status = DownloadStatus.COMPLETED if os.path.exists(target_path) else DownloadStatus.QUEUED
        self.error = ""
        self.phase = ""                              # نص إضافي: "دمج..." "تحويل..."
        self.size = os.path.getsize(target_path) if self.status == DownloadStatus.COMPLETED else -1
        self._done_parts = 0                         # بايتات أجزاء سابقة (فيديو ثم صوت)
        self._cur = 0
        self._cur_total = 0
        self._speed = 0.0
        self._eta = -1
        self._stop = threading.Event()
        self._main: threading.Thread | None = None
        self._last_file = None
        self._planned_total = -1

    # ------------------------------------------------ info
    @property
    def downloaded(self) -> int:
        if self.status == DownloadStatus.COMPLETED:
            return self.size
        return self._done_parts + self._cur

    @property
    def progress(self) -> float:
        if self.status == DownloadStatus.COMPLETED:
            return 100.0
        if self.size <= 0:
            return 0.0
        return min(99.9, self.downloaded * 100.0 / self.size)

    @property
    def speed(self) -> float:
        return self._speed if self.status == DownloadStatus.DOWNLOADING else 0.0

    def eta(self, speed: float) -> float:
        if self.size > 0 and speed > 0:
            return max(0, (self.size - self.downloaded) / speed)
        return self._eta

    def set_url(self, url: str, headers: dict | None = None):
        self.url = url
        if headers is not None:
            self.headers = headers

    def segments_snapshot(self):
        if self.size <= 0:
            return []
        return [(0, self.size - 1, min(self.downloaded, self.size), self.status == DownloadStatus.DOWNLOADING)]

    @property
    def is_running(self) -> bool:
        return self._main is not None and self._main.is_alive()

    # ------------------------------------------------ control
    def start(self):
        if self.is_running or self.status == DownloadStatus.COMPLETED:
            return
        self._stop.clear()
        self.error = ""
        self.phase = ""
        self.status = DownloadStatus.DOWNLOADING
        self._main = threading.Thread(target=self._run, daemon=True)
        self._main.start()

    def pause(self):
        self._stop.set()
        if self.status == DownloadStatus.DOWNLOADING:
            self.status = DownloadStatus.PAUSED

    def wait(self, timeout=None):
        if self._main:
            self._main.join(timeout)

    def delete_files(self, also_complete=False):
        self.pause()
        self.wait(10)
        for p in glob.glob(glob.escape(self.stem) + ".*"):
            if p == self.target and not also_complete:
                continue
            try:
                os.remove(p)
            except OSError:
                pass

    # ------------------------------------------------ hooks
    def _hook(self, d):
        if self._stop.is_set():
            raise DownloadCancelled("paused")
        st = d.get("status")
        fn = d.get("filename")
        if st == "downloading":
            if fn != self._last_file:
                # ملف جديد (مثلاً الصوت بعد الفيديو): أضف حجم السابق كمكتمل
                if self._last_file is not None:
                    self._done_parts += self._cur_total or self._cur
                self._last_file = fn
            self._cur = d.get("downloaded_bytes") or 0
            self._cur_total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            self._speed = d.get("speed") or 0.0
            self._eta = d.get("eta") if d.get("eta") is not None else -1
            if self._planned_total <= 0 and self._cur_total:
                self.size = self._done_parts + int(self._cur_total)
            self.phase = ""
        elif st == "finished":
            self._cur = d.get("total_bytes") or d.get("downloaded_bytes") or self._cur

    def _pp_hook(self, d):
        if d.get("status") == "started":
            pp = d.get("postprocessor", "")
            self.phase = {"Merger": "دمج الصوت والصورة...", "FFmpegExtractAudio": "تحويل إلى MP3...",
                          "FixupM3u8": "إصلاح الملف...", "MoveFiles": ""}.get(pp, "معالجة...")

    # ------------------------------------------------ worker
    def _run(self):
        try:
            if not HAVE_YTDLP:
                raise RuntimeError("مكتبة yt-dlp غير مثبتة")
            ff = ffmpeg_path()
            q = self.quality
            opts = _base_opts()
            opts.update({
                "format": format_selector(q, bool(ff)),
                "outtmpl": self.stem + ".%(ext)s",
                "noplaylist": True,
                "continuedl": True,
                "concurrent_fragment_downloads": max(1, min(16, self.connections)),
                "progress_hooks": [self._hook],
                "postprocessor_hooks": [self._pp_hook],
                "overwrites": False,
            })
            if self.headers.get("User-Agent") or self.headers.get("Referer"):
                opts["http_headers"] = {k: v for k, v in self.headers.items()
                                        if k in ("User-Agent", "Referer")}
            if GLOBAL_LIMITER.rate > 0:
                opts["ratelimit"] = GLOBAL_LIMITER.rate
            if q == "mp3" and ff:
                opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                           "preferredquality": "192"}]
            elif q not in ("mp3", "m4a") and ff:
                opts["merge_output_format"] = "mp4"

            self._done_parts = self._cur = self._cur_total = 0
            self._last_file = None
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(self.url, download=False)
                # الحجم الكلي المتوقع (فيديو + صوت)
                req = info.get("requested_formats") or [info]
                tot = sum((f.get("filesize") or f.get("filesize_approx") or 0) for f in req)
                if tot > 0:
                    self._planned_total = self.size = tot
                if self._stop.is_set():
                    raise DownloadCancelled("paused")
                ydl.process_info(info)
                final = self._find_output(ydl, info)

            if final and final != self.target and os.path.exists(final):
                if os.path.splitext(final)[1].lower() == os.path.splitext(self.target)[1].lower():
                    os.replace(final, self.target)
                else:
                    self.target = final          # امتداد مختلف (مثلاً webm بدون ffmpeg)
            if not os.path.exists(self.target):
                raise RuntimeError("لم يتم العثور على الملف الناتج")
            self.size = os.path.getsize(self.target)
            self.phase = ""
            self.status = DownloadStatus.COMPLETED
        except DownloadCancelled:
            self.status = DownloadStatus.PAUSED
        except Exception as e:
            if self._stop.is_set():
                self.status = DownloadStatus.PAUSED
            else:
                msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
                self.error = msg[:300]
                self.status = DownloadStatus.ERROR
        finally:
            self.phase = "" if self.status != DownloadStatus.ERROR else self.phase
            if self.on_finish:
                try:
                    self.on_finish(self)
                except Exception:
                    pass

    def _find_output(self, ydl, info) -> str | None:
        ext = os.path.splitext(self.target)[1]
        if os.path.exists(self.target):
            return self.target
        cands = [p for p in glob.glob(glob.escape(self.stem) + ".*")
                 if not p.endswith((".part", ".ytdl", ".temp")) and not re.search(r"\.f\d+\.", p)]
        same = [p for p in cands if p.endswith(ext)]
        return (same or cands or [None])[0]


def media_target_name(title: str, quality: str) -> str:
    ext = ".mp3" if quality == "mp3" else ".m4a" if quality == "m4a" else ".mp4"
    return safe_filename(title)[:150] + ext
