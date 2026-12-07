"""
محرك التحميل المقسّم (Segmented Download Engine)
- يقسم الملف لأجزاء تُحمَّل بالتوازي عبر HTTP Range
- إيقاف واستكمال مع حفظ حالة الأجزاء في ملف .tdm.json
- تقسيم ديناميكي: الخيط الذي ينتهي يأخذ نصف أكبر جزء متبقٍ (مثل IDM)
- إعادة محاولة تلقائية عند انقطاع الاتصال
- حد سرعة مشترك (Token Bucket)
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, asdict, field

import requests

CHUNK = 64 * 1024
MIN_SPLIT = 512 * 1024          # أصغر حجم جزء يمكن تقسيمه ديناميكياً
STATE_SAVE_EVERY = 1.0          # ثانية
MAX_RETRIES = 8
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")


# ---------------------------------------------------------------- Speed limit
class SpeedLimiter:
    """Token bucket مشترك بين كل التحميلات. rate = بايت/ثانية، 0 = بلا حد."""

    def __init__(self, rate: int = 0):
        self._lock = threading.Lock()
        self.rate = rate
        self._tokens = 0.0
        self._last = time.monotonic()

    def set_rate(self, rate: int):
        with self._lock:
            self.rate = max(0, int(rate))
            self._tokens = 0.0
            self._last = time.monotonic()

    def consume(self, n: int, stop: threading.Event):
        while not stop.is_set():
            with self._lock:
                if self.rate <= 0:
                    return
                now = time.monotonic()
                self._tokens = min(self.rate / 4, self._tokens + (now - self._last) * self.rate)
                self._last = now
                if self._tokens >= n or self._tokens >= self.rate / 4:
                    self._tokens -= n
                    return
                wait = (n - self._tokens) / self.rate
            time.sleep(min(wait, 0.2))


GLOBAL_LIMITER = SpeedLimiter(0)


# ---------------------------------------------------------------- Probe
@dataclass
class ProbeResult:
    url: str
    filename: str
    size: int            # -1 = غير معروف
    resumable: bool
    content_type: str = ""


def _filename_from_cd(cd: str) -> str | None:
    if not cd:
        return None
    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd)
    if m:
        return urllib.parse.unquote(m.group(1).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"?([^";]+)"?', cd)
    if m:
        name = m.group(1).strip()
        try:  # بعض السيرفرات ترسل UTF-8 كـ latin-1
            name = name.encode("latin-1").decode("utf-8")
        except Exception:
            pass
        return name
    return None


def safe_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().strip(".")
    return name[:200] or "download"


def filename_from_url(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    name = urllib.parse.unquote(os.path.basename(path))
    return safe_filename(name) if name else "download"


def build_session(headers: dict | None = None) -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = DEFAULT_UA
    s.headers["Accept-Encoding"] = "identity"   # مهم: لا ضغط حتى تكون الـ Range دقيقة
    for k, v in (headers or {}).items():
        if v:
            s.headers[k] = v
    return s


def probe(url: str, headers: dict | None = None, timeout: int = 20) -> ProbeResult:
    """يفحص الرابط: الحجم، الاسم، ودعم الاستكمال."""
    s = build_session(headers)
    r = s.get(url, headers={"Range": "bytes=0-0"}, stream=True, timeout=timeout, allow_redirects=True)
    try:
        r.raise_for_status()
        final_url = r.url
        name = _filename_from_cd(r.headers.get("Content-Disposition", "")) or filename_from_url(final_url)
        ctype = r.headers.get("Content-Type", "")
        size, resumable = -1, False
        if r.status_code == 206:
            cr = r.headers.get("Content-Range", "")
            m = re.search(r"/(\d+)", cr)
            if m:
                size = int(m.group(1))
                resumable = True
        else:
            cl = r.headers.get("Content-Length")
            if cl and cl.isdigit():
                size = int(cl)
        if "." not in name:
            ext = _ext_from_ctype(ctype)
            if ext:
                name += ext
        return ProbeResult(final_url, safe_filename(name), size, resumable, ctype)
    finally:
        r.close()
        s.close()


def _ext_from_ctype(ctype: str) -> str:
    table = {"application/zip": ".zip", "application/pdf": ".pdf", "video/mp4": ".mp4",
             "audio/mpeg": ".mp3", "application/x-msdownload": ".exe",
             "application/vnd.android.package-archive": ".apk", "image/jpeg": ".jpg",
             "image/png": ".png", "application/x-rar-compressed": ".rar"}
    return table.get(ctype.split(";")[0].strip().lower(), "")


# ---------------------------------------------------------------- Segments
@dataclass
class Segment:
    start: int
    end: int             # شامل (inclusive). -1 = حتى النهاية (حجم غير معروف)
    done: int = 0        # البايتات المكتملة من بداية الجزء
    active: bool = field(default=False, compare=False)

    @property
    def pos(self) -> int:
        return self.start + self.done

    @property
    def remaining(self) -> int:
        return -1 if self.end < 0 else max(0, self.end - self.pos + 1)

    @property
    def finished(self) -> bool:
        return self.end >= 0 and self.pos > self.end


class DownloadStatus:
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    COMPLETED = "completed"
    ERROR = "error"


class SegmentedDownload:
    """تحميل واحد. الواجهة تقرأ الخصائص (downloaded/speed/...) بشكل دوري."""

    def __init__(self, url: str, target_path: str, headers: dict | None = None,
                 connections: int = 8, limiter: SpeedLimiter | None = None,
                 on_finish=None):
        self.url = url
        self.target = target_path
        self.part = target_path + ".part"
        self.state_file = target_path + ".tdm.json"
        self.headers = headers or {}
        self.connections = max(1, min(32, connections))
        self.limiter = limiter or GLOBAL_LIMITER
        self.on_finish = on_finish

        self.size = -1
        self.resumable = False
        self.segments: list[Segment] = []
        self.status = DownloadStatus.QUEUED
        self.error = ""

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._main: threading.Thread | None = None
        self._speed_samples: list[tuple[float, int]] = []
        self._fh = None
        self._load_state()

    # ------------------------------------------------ public info
    @property
    def downloaded(self) -> int:
        with self._lock:
            return sum(s.done for s in self.segments)

    @property
    def progress(self) -> float:
        if self.status == DownloadStatus.COMPLETED:
            return 100.0
        if self.size <= 0:
            return 0.0
        return min(100.0, self.downloaded * 100.0 / self.size)

    @property
    def speed(self) -> float:
        """بايت/ثانية على آخر ~3 ثوانٍ."""
        now = time.monotonic()
        cur = self.downloaded
        self._speed_samples.append((now, cur))
        self._speed_samples = [p for p in self._speed_samples if now - p[0] <= 3.0]
        if self.status != DownloadStatus.DOWNLOADING or len(self._speed_samples) < 2:
            return 0.0
        t0, b0 = self._speed_samples[0]
        return (cur - b0) / (now - t0) if now > t0 else 0.0

    def eta(self, speed: float) -> float:
        if self.size <= 0 or speed <= 0:
            return -1
        return (self.size - self.downloaded) / speed

    def set_url(self, url: str, headers: dict | None = None):
        """تجديد الرابط المنتهي مع الاحتفاظ بالأجزاء المكتملة."""
        self.url = url
        if headers is not None:
            self.headers = headers
        if self.segments:
            self._save_state()

    def segments_snapshot(self) -> list[tuple[int, int, int, bool]]:
        with self._lock:
            return [(s.start, s.end, s.done, s.active) for s in self.segments]

    @property
    def is_running(self) -> bool:
        return self._main is not None and self._main.is_alive()

    # ------------------------------------------------ control
    def start(self):
        if self.is_running or self.status == DownloadStatus.COMPLETED:
            return
        self._stop.clear()
        self._user_stop = False
        self.error = ""
        self.status = DownloadStatus.DOWNLOADING
        self._main = threading.Thread(target=self._run, daemon=True)
        self._main.start()

    def pause(self):
        self._user_stop = True
        self._stop.set()
        if self.status == DownloadStatus.DOWNLOADING:
            self.status = DownloadStatus.PAUSED

    def wait(self, timeout=None):
        if self._main:
            self._main.join(timeout)

    def delete_files(self, also_complete=False):
        self.pause()
        self.wait(5)
        paths = [self.part, self.state_file] + ([self.target] if also_complete else [])
        for p in paths:
            try:
                os.remove(p)
            except OSError:
                pass

    # ------------------------------------------------ state persistence
    def _save_state(self):
        with self._lock:
            data = {"url": self.url, "size": self.size, "resumable": self.resumable,
                    "segments": [{"start": s.start, "end": s.end, "done": s.done} for s in self.segments]}
        tmp = self.state_file + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.state_file)
        except OSError:
            pass

    def _load_state(self):
        if os.path.exists(self.target) and not os.path.exists(self.part):
            self.status = DownloadStatus.COMPLETED
            self.size = os.path.getsize(self.target)
            self.segments = [Segment(0, self.size - 1, self.size)]
            return
        if not (os.path.exists(self.state_file) and os.path.exists(self.part)):
            return
        try:
            with open(self.state_file, encoding="utf-8") as f:
                d = json.load(f)
            self.size = d["size"]
            self.resumable = d["resumable"]
            self.segments = [Segment(x["start"], x["end"], x["done"]) for x in d["segments"]]
            if self.segments:
                self.status = DownloadStatus.PAUSED
        except Exception:
            self.segments = []

    # ------------------------------------------------ main worker
    def _run(self):
        try:
            if not self.segments:
                self._initialize()
            elif not self.resumable:
                # لا يمكن استكمال سيرفر لا يدعم Range → البدء من الصفر
                self.segments = [Segment(0, self.size - 1 if self.size > 0 else -1)]
            self._open_part()

            n = self.connections if self.resumable else 1
            pending = [s for s in self.segments if not s.finished]
            self._threads = []
            for seg in pending[:n]:
                self._spawn(seg)
            # أجزاء زيادة من جلسة سابقة تنتظر خيوطاً فاضية
            last_save = time.monotonic()
            while True:
                alive = [t for t in self._threads if t.is_alive()]
                with self._lock:
                    waiting = [s for s in self.segments if not s.finished and not s.active and s.end >= 0]
                if len(alive) < n and not self._stop.is_set():
                    if waiting:
                        self._spawn(waiting[0])
                        continue
                    stolen = self._steal_work()   # خيوط فاضية → قسّم أكبر جزء
                    if stolen:
                        self._spawn(stolen)
                        continue
                if not alive:
                    break
                if time.monotonic() - last_save >= STATE_SAVE_EVERY:
                    self._save_state()
                    last_save = time.monotonic()
                time.sleep(0.1)

            self._close_part()
            self._save_state()

            if self.error and not getattr(self, "_user_stop", False):
                self.status = DownloadStatus.ERROR
            elif self._stop.is_set():
                self.status = DownloadStatus.PAUSED
            elif self._all_done():
                self._finalize()
                self.status = DownloadStatus.COMPLETED
            else:
                self.status = DownloadStatus.ERROR
                self.error = self.error or "لم يكتمل التحميل"
        except Exception as e:  # noqa
            self._close_part()
            self.error = str(e)
            self.status = DownloadStatus.ERROR
        finally:
            if self.on_finish:
                try:
                    self.on_finish(self)
                except Exception:
                    pass

    def _all_done(self) -> bool:
        with self._lock:
            if self.size < 0:
                return all(s.end >= 0 or s.done > 0 for s in self.segments) and not self.error
            return sum(s.done for s in self.segments) >= self.size

    def _initialize(self):
        info = probe(self.url, self.headers)
        self.url = info.url
        self.size = info.size
        self.resumable = info.resumable and info.size > 0
        if self.resumable:
            n = max(1, min(self.connections, self.size // MIN_SPLIT or 1))
            step = self.size // n
            self.segments = []
            for i in range(n):
                st = i * step
                en = self.size - 1 if i == n - 1 else (i + 1) * step - 1
                self.segments.append(Segment(st, en))
        else:
            self.segments = [Segment(0, self.size - 1 if self.size > 0 else -1)]
        os.makedirs(os.path.dirname(self.target) or ".", exist_ok=True)
        with open(self.part, "wb") as f:
            if self.size > 0:
                f.truncate(self.size)   # حجز المساحة مسبقاً
        self._save_state()

    def _open_part(self):
        if not os.path.exists(self.part):
            with open(self.part, "wb") as f:
                if self.size > 0:
                    f.truncate(self.size)
        self._fh = open(self.part, "r+b")
        self._fh_lock = threading.Lock()

    def _close_part(self):
        if self._fh:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None

    def _finalize(self):
        if self.size < 0:  # حجم غير معروف: نقص الملف عند آخر بايت مكتوب
            total = sum(s.done for s in self.segments)
            with open(self.part, "r+b") as f:
                f.truncate(total)
            self.size = total
        if os.path.exists(self.target):
            os.remove(self.target)
        os.replace(self.part, self.target)
        try:
            os.remove(self.state_file)
        except OSError:
            pass

    def _spawn(self, seg: Segment):
        with self._lock:
            seg.active = True
        t = threading.Thread(target=self._segment_worker, args=(seg,), daemon=True)
        self._threads.append(t)
        t.start()

    # ------------------------------------------------ dynamic split
    def _steal_work(self) -> Segment | None:
        """يأخذ النصف الثاني من أكبر جزء متبقٍ ويعيده كجزء جديد."""
        if not self.resumable:
            return None
        with self._lock:
            cands = [s for s in self.segments if s.end >= 0 and s.remaining >= 2 * MIN_SPLIT]
            if not cands:
                return None
            big = max(cands, key=lambda s: s.remaining)
            # +CHUNK: لا نقسم داخل قطعة قد تكون قيد الكتابة الآن
            mid = max(big.pos + big.remaining // 2, big.pos + CHUNK)
            if mid > big.end:
                return None
            new = Segment(mid, big.end)
            big.end = mid - 1
            self.segments.append(new)
            self.segments.sort(key=lambda s: s.start)
            new.active = True
            return new

    def _segment_worker(self, seg: Segment):
        session = build_session(self.headers)
        retries = 0
        try:
            while not self._stop.is_set():
                if seg.finished:
                    with self._lock:
                        seg.active = False
                    nxt = self._steal_work()
                    if nxt is None:
                        return
                    seg = nxt
                    retries = 0
                    continue
                try:
                    self._fetch_range(session, seg)
                    retries = 0
                    if seg.end < 0:   # حجم غير معروف وانتهى الـ stream
                        with self._lock:
                            seg.end = seg.start + seg.done - 1
                        return
                except _FatalError as e:
                    self.error = str(e)
                    self._stop.set()
                    return
                except Exception as e:  # شبكة: أعد المحاولة
                    retries += 1
                    if retries > MAX_RETRIES:
                        self.error = f"فشل الاتصال: {e}"
                        self._stop.set()
                        return
                    if not self.resumable:
                        with self._lock:   # لا استكمال → من الأول
                            seg.done = 0
                    self._stop.wait(min(30, 2 ** retries))
        finally:
            with self._lock:
                seg.active = False
            session.close()

    def _fetch_range(self, session: requests.Session, seg: Segment):
        hdrs = {}
        if self.resumable:
            hdrs["Range"] = f"bytes={seg.pos}-{seg.end}"
        with session.get(self.url, headers=hdrs, stream=True, timeout=(15, 30)) as r:
            if r.status_code in (401, 403, 404, 410):
                raise _FatalError(f"انتهت صلاحية الرابط أو مرفوض ({r.status_code}) — زر يمين ← تحديث الرابط")
            if self.resumable and r.status_code != 206:
                raise IOError(f"السيرفر لم يرجع 206 (رجع {r.status_code})")
            r.raise_for_status()
            for chunk in r.iter_content(CHUNK):
                if self._stop.is_set():
                    return
                if not chunk:
                    continue
                self.limiter.consume(len(chunk), self._stop)
                with self._lock:
                    if seg.end >= 0:
                        allowed = seg.end - seg.pos + 1     # قد يكون end تقلص بسبب التقسيم
                        if allowed <= 0:
                            return
                        chunk = chunk[:allowed]
                    pos = seg.pos
                with self._fh_lock:
                    self._fh.seek(pos)
                    self._fh.write(chunk)
                with self._lock:
                    seg.done += len(chunk)
                    if seg.finished:
                        return


class _FatalError(Exception):
    pass


# ---------------------------------------------------------------- helpers
def human_size(n: float) -> str:
    if n is None or n < 0:
        return "غير معروف"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024


def human_time(sec: float) -> str:
    if sec is None or sec < 0:
        return "—"
    sec = int(sec)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
