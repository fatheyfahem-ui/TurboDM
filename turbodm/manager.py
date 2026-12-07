"""
مدير التحميلات: الطابور، التصنيفات، الحفظ، الجدولة، والإعدادات.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict

from .engine import (SegmentedDownload, DownloadStatus, GLOBAL_LIMITER, safe_filename, probe, human_size)
from .media import MediaDownload

APP_NAME = "TurboDM"


def app_data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def default_download_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "Downloads", APP_NAME)


# ---------------------------------------------------------------- categories
CATEGORIES = {
    "Compressed": ("مضغوطة", ["zip", "rar", "7z", "tar", "gz", "bz2", "xz", "iso"]),
    "Documents": ("مستندات", ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "csv", "epub"]),
    "Music": ("موسيقى", ["mp3", "wav", "aac", "flac", "ogg", "m4a", "wma"]),
    "Video": ("فيديو", ["mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v", "3gp", "ts"]),
    "Programs": ("برامج", ["exe", "msi", "apk", "dmg", "deb", "bat", "appx", "msix"]),
    "Images": ("صور", ["jpg", "jpeg", "png", "gif", "bmp", "webp", "svg"]),
    "General": ("عامة", []),
}


def category_for(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    for key, (_, exts) in CATEGORIES.items():
        if ext in exts:
            return key
    return "General"


# ---------------------------------------------------------------- settings
@dataclass
class Settings:
    download_dir: str = field(default_factory=default_download_dir)
    use_category_folders: bool = True
    max_parallel: int = 3
    connections: int = 8
    speed_limit_kb: int = 0                     # 0 = بلا حد
    monitor_clipboard: bool = True
    browser_port: int = 9614
    capture_exts: str = ("zip rar 7z iso exe msi apk pdf mp3 mp4 mkv avi mov "
                         "docx xlsx pptx tar gz flac wav m4a webm")
    start_minimized: bool = False
    start_with_windows: bool = False
    theme: str = "system"                      # light | dark | system
    # التحديث التلقائي
    auto_update_ytdlp: bool = True
    last_ytdlp_update: float = 0
    update_repo: str = ""                      # مثال: fathy/TurboDM على GitHub
    auto_check_updates: bool = True
    last_update_check: float = 0
    skipped_version: str = ""
    # الجدولة
    schedule_enabled: bool = False
    schedule_start: str = "02:00"
    schedule_stop: str = ""                     # فارغ = لا إيقاف
    shutdown_when_done: bool = False

    @classmethod
    def load(cls) -> "Settings":
        p = os.path.join(app_data_dir(), "settings.json")
        s = cls()
        try:
            with open(p, encoding="utf-8") as f:
                for k, v in json.load(f).items():
                    if hasattr(s, k):
                        setattr(s, k, v)
        except Exception:
            pass
        return s

    def save(self):
        p = os.path.join(app_data_dir(), "settings.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- items
@dataclass
class DownloadItem:
    id: str
    url: str
    filename: str
    save_dir: str
    category: str
    headers: dict = field(default_factory=dict)
    connections: int = 8
    status: str = DownloadStatus.QUEUED
    size: int = -1
    added: float = field(default_factory=time.time)
    finished_at: float = 0
    error: str = ""
    in_queue: bool = True          # جزء من الطابور (يبدأ تلقائياً)
    kind: str = "http"             # http | media (يوتيوب وغيره)
    quality: str = "best"

    @property
    def path(self) -> str:
        return os.path.join(self.save_dir, self.filename)


class DownloadManager:
    """
    الواجهة تستدعي tick() كل نصف ثانية تقريباً:
    تحدث الحالات، تبدأ العناصر المنتظرة، وتنفذ الجدولة.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self.items: dict[str, DownloadItem] = {}
        self.engines: dict[str, SegmentedDownload] = {}
        self.queue_running = True
        self._lock = threading.RLock()
        self._db = os.path.join(app_data_dir(), "downloads.json")
        self._last_sched_minute = ""
        self.listeners = []   # callbacks(event, item)
        self.awaiting_refresh = None   # id عنصر ينتظر رابطاً جديداً من المتصفح
        self.apply_settings()
        self.load()

    # ---------------------------------------------- events
    def _emit(self, event: str, item: DownloadItem | None = None):
        for cb in list(self.listeners):
            try:
                cb(event, item)
            except Exception:
                pass

    def apply_settings(self):
        GLOBAL_LIMITER.set_rate(self.settings.speed_limit_kb * 1024)

    # ---------------------------------------------- persistence
    def load(self):
        try:
            with open(self._db, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return
        for d in data:
            try:
                it = DownloadItem(**d)
            except TypeError:
                continue
            if it.status == DownloadStatus.DOWNLOADING:
                it.status = DownloadStatus.PAUSED
            self.items[it.id] = it

    def save(self):
        with self._lock:
            data = [asdict(i) for i in self.items.values()]
        tmp = self._db + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._db)

    # ---------------------------------------------- add / control
    def target_dir_for(self, filename: str) -> str:
        base = self.settings.download_dir
        if self.settings.use_category_folders:
            return os.path.join(base, category_for(filename))
        return base

    def unique_name(self, folder: str, filename: str) -> str:
        filename = safe_filename(filename)
        taken = {i.filename.lower() for i in self.items.values() if i.save_dir == folder}
        base, ext = os.path.splitext(filename)
        n, cand = 1, filename
        while cand.lower() in taken or os.path.exists(os.path.join(folder, cand)):
            n += 1
            cand = f"{base} ({n}){ext}"
        return cand

    def add(self, url: str, filename: str, save_dir: str | None = None,
            headers: dict | None = None, start_now: bool = True,
            connections: int | None = None, size: int = -1,
            later: bool = False, kind: str = "http", quality: str = "best") -> DownloadItem:
        """start_now: ابدأ فوراً | start_now=False: أضف للطابور | later=True: احفظ فقط."""
        save_dir = save_dir or self.target_dir_for(filename)
        os.makedirs(save_dir, exist_ok=True)
        filename = self.unique_name(save_dir, filename)
        it = DownloadItem(id=uuid.uuid4().hex[:12], url=url, filename=filename,
                          save_dir=save_dir, category=category_for(filename),
                          headers=headers or {}, size=size,
                          connections=connections or self.settings.connections,
                          in_queue=True, kind=kind, quality=quality)
        if kind == "media":
            it.category = "Music" if quality in ("mp3", "m4a") else "Video"
        if later:
            it.status, it.in_queue = DownloadStatus.PAUSED, False
        with self._lock:
            self.items[it.id] = it
        if start_now and not later:
            self.start(it.id, force=True)
        self.save()
        self._emit("added", it)
        return it

    def _engine(self, it: DownloadItem) -> SegmentedDownload:
        eng = self.engines.get(it.id)
        if eng is None:
            cb = lambda e, i=it: self._on_engine_finish(i, e)
            if it.kind == "media":
                eng = MediaDownload(it.url, it.path, it.quality, it.connections, it.headers, on_finish=cb)
            else:
                eng = SegmentedDownload(it.url, it.path, it.headers, it.connections, on_finish=cb)
            self.engines[it.id] = eng
        return eng

    def start(self, item_id: str, force: bool = False):
        """force=True يبدأ فوراً حتى لو تعدى الحد الأقصى (مثل زر "ابدأ الآن")."""
        it = self.items.get(item_id)
        if not it or it.status == DownloadStatus.COMPLETED:
            return
        if not force and self.active_count() >= self.settings.max_parallel:
            it.status = DownloadStatus.QUEUED
            it.in_queue = True
            return
        eng = self._engine(it)
        eng.connections = it.connections
        eng.start()
        it.status = DownloadStatus.DOWNLOADING
        it.error = ""
        self._emit("changed", it)

    def pause(self, item_id: str):
        it = self.items.get(item_id)
        if not it:
            return
        eng = self.engines.get(item_id)
        if eng:
            eng.pause()
        if it.status in (DownloadStatus.DOWNLOADING, DownloadStatus.QUEUED):
            it.status = DownloadStatus.PAUSED
            it.in_queue = False
        self._emit("changed", it)
        self.save()

    def remove(self, item_id: str, delete_file: bool = False):
        it = self.items.get(item_id)
        if it and it.kind == "media" and item_id not in self.engines:
            self._engine(it)                    # لحذف ملفات .part الخاصة بالفيديو
        it = self.items.pop(item_id, None)
        eng = self.engines.pop(item_id, None)
        if it:
            if eng:
                eng.delete_files(also_complete=delete_file)
            else:
                for p in (it.path + ".part", it.path + ".tdm.json") + ((it.path,) if delete_file else ()):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
        self.save()
        self._emit("removed", it)

    def redownload(self, item_id: str):
        it = self.items.get(item_id)
        if not it:
            return
        eng = self.engines.pop(item_id, None)
        if eng:
            eng.delete_files(also_complete=True)
        it.status = DownloadStatus.QUEUED
        it.in_queue = True
        self.start(item_id, force=True)

    # ---------------------------------------------- refresh expired link
    def refresh_url(self, item_id: str, new_url: str, headers: dict | None = None) -> str:
        """
        يستبدل رابط تحميل منتهي برابط جديد ويحتفظ بما تم تحميله.
        يرجع "" عند النجاح أو رسالة الخطأ. (يتصل بالشبكة: استدعه من خيط خلفي)
        """
        it = self.items.get(item_id)
        if not it:
            return "العنصر غير موجود"
        if it.status == DownloadStatus.COMPLETED:
            return "هذا التحميل مكتمل بالفعل"
        eng = self._engine(it)
        if eng.is_running:
            eng.pause()
            eng.wait(10)
        if it.kind == "http":
            try:
                info = probe(new_url, headers or it.headers)
            except Exception as e:
                return f"تعذّر فتح الرابط الجديد: {e}"
            old = eng.size if eng.size > 0 else it.size
            if old > 0 and info.size > 0 and info.size != old:
                return (f"الرابط الجديد لملف مختلف: الحجم {human_size(info.size)} "
                        f"بينما الملف الأصلي {human_size(old)}")
            if eng.downloaded > 0 and not info.resumable:
                return "السيرفر الجديد لا يدعم الاستكمال؛ يجب إعادة التحميل من البداية"
            new_url = info.url
        it.url = new_url
        if headers:
            it.headers = headers
        eng.set_url(new_url, headers if headers else None)
        it.error = ""
        it.status = DownloadStatus.PAUSED
        self.save()
        self.start(item_id, force=True)
        return ""

    def find_refresh_candidate(self, filename: str, size: int = -1):
        """تحميل متوقف/فاشل بنفس الاسم (والحجم إن عُرف) → غالباً الرابط الجديد له."""
        name = (filename or "").lower()
        for it in self.items.values():
            if it.kind != "http" or it.status not in (DownloadStatus.ERROR, DownloadStatus.PAUSED):
                continue
            if name and it.filename.lower() == name and (size <= 0 or it.size <= 0 or it.size == size):
                return it
        return None

    def start_all(self):
        self.queue_running = True
        for it in self.items.values():
            if it.status in (DownloadStatus.PAUSED, DownloadStatus.ERROR, DownloadStatus.QUEUED):
                it.status = DownloadStatus.QUEUED
                it.in_queue = True
        self._fill_slots()

    def stop_all(self):
        self.queue_running = False
        for it in list(self.items.values()):
            if it.status in (DownloadStatus.DOWNLOADING, DownloadStatus.QUEUED):
                self.pause(it.id)

    def active_count(self) -> int:
        return sum(1 for e in self.engines.values() if e.is_running)

    # ---------------------------------------------- engine callbacks / tick
    def _on_engine_finish(self, it: DownloadItem, eng: SegmentedDownload):
        # يُستدعى من خيط المحرك: نكتفي بتحديث البيانات، والواجهة تقرأها في tick
        it.status = eng.status
        it.size = eng.size
        it.error = eng.error
        if eng.status == DownloadStatus.COMPLETED:
            if os.path.basename(eng.target) != it.filename:   # الامتداد الفعلي قد يختلف
                it.filename = os.path.basename(eng.target)
            it.finished_at = time.time()
            it.in_queue = False
        it._notify = eng.status   # type: ignore[attr-defined]

    def _fill_slots(self):
        if not self.queue_running:
            return
        free = self.settings.max_parallel - self.active_count()
        if free <= 0:
            return
        waiting = sorted((i for i in self.items.values()
                          if i.status == DownloadStatus.QUEUED and i.in_queue),
                         key=lambda i: i.added)
        for it in waiting[:free]:
            self.start(it.id, force=True)

    def tick(self):
        changed = False
        for it in list(self.items.values()):
            eng = self.engines.get(it.id)
            if eng and eng.size > 0 and it.size != eng.size:
                it.size = eng.size
            note = getattr(it, "_notify", None)
            if note:
                del it._notify
                changed = True
                self._emit("completed" if note == DownloadStatus.COMPLETED else "changed", it)
        self._fill_slots()
        self._run_schedule()
        if changed:
            self.save()
            self._check_all_done()

    # ---------------------------------------------- scheduler
    def _run_schedule(self):
        s = self.settings
        if not s.schedule_enabled:
            return
        now = time.strftime("%H:%M")
        if now == self._last_sched_minute:
            return
        self._last_sched_minute = now
        if now == s.schedule_start:
            self.start_all()
            self._emit("schedule_started")
        elif s.schedule_stop and now == s.schedule_stop:
            self.stop_all()
            self._emit("schedule_stopped")

    def _check_all_done(self):
        if not self.settings.shutdown_when_done:
            return
        pending = [i for i in self.items.values()
                   if i.status in (DownloadStatus.DOWNLOADING, DownloadStatus.QUEUED) and i.in_queue]
        if not pending and any(i.status == DownloadStatus.COMPLETED for i in self.items.values()):
            self._emit("all_done_shutdown")

    @staticmethod
    def shutdown_computer():
        if sys.platform.startswith("win"):
            os.system('shutdown /s /t 60 /c "TurboDM: اكتملت التحميلات - سيتم إيقاف الجهاز خلال دقيقة"')

    def shutdown(self):
        running = [i for i in self.items.values() if i.status == DownloadStatus.DOWNLOADING]
        for eng in self.engines.values():
            eng.pause()
        for eng in self.engines.values():
            eng.wait(3)
        for it in running:               # يكمل تلقائياً في التشغيل القادم
            it.status = DownloadStatus.QUEUED
            it.in_queue = True
            it.__dict__.pop("_notify", None)
        self.save()

    # ---------------------------------------------- stats for UI
    def stats(self, item_id: str):
        """(downloaded, size, percent, speed, eta)"""
        it = self.items[item_id]
        eng = self.engines.get(item_id)
        if eng is None:
            if it.status == DownloadStatus.COMPLETED:
                return it.size, it.size, 100.0, 0.0, -1
            # حالة محفوظة من جلسة سابقة
            if it.kind == "http" and os.path.exists(it.path + ".tdm.json"):
                eng = self._engine(it)
            else:
                return 0, it.size, 0.0, 0.0, -1
        sp = eng.speed
        return eng.downloaded, eng.size, eng.progress, sp, eng.eta(sp)
