"""
الواجهة الرسومية العربية لـ TurboDM (PySide6)
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time

from PySide6.QtCore import (Qt, QAbstractTableModel, QModelIndex, QTimer, Signal, QObject,
                            QSortFilterProxyModel, QRectF, QPointF, QTime, QUrl)
from PySide6.QtGui import (QAction, QIcon, QPainter, QColor, QPixmap, QPolygonF, QFont,
                           QDesktopServices, QGuiApplication, QPen, QBrush, QLinearGradient)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTreeWidget,
    QTreeWidgetItem, QTableView, QHeaderView, QAbstractItemView, QToolBar, QStyledItemDelegate,
    QStyleOptionProgressBar, QStyle, QDialog, QFormLayout, QLineEdit, QSpinBox, QPushButton,
    QLabel, QFileDialog, QCheckBox, QDialogButtonBox, QMessageBox, QMenu, QSystemTrayIcon,
    QTimeEdit, QGroupBox, QSizePolicy, QComboBox, QTabWidget, QPlainTextEdit, QStatusBar, QProgressBar, QGridLayout,
)

from .engine import probe, human_size as _hs, human_time, DownloadStatus, filename_from_url
from .manager import DownloadManager, Settings, CATEGORIES, category_for
from .server import BrowserBridge
from . import system, updater, __version__
from . import media
from .media import is_media_url, probe_media, QUALITIES, media_target_name

def human_size(n):
    # علامة LRM حتى يظهر "12.5 MB" بالترتيب الصحيح داخل واجهة RTL
    return "\u200e" + _hs(n)


STATUS_AR = {
    DownloadStatus.QUEUED: "في الانتظار",
    DownloadStatus.DOWNLOADING: "جاري التحميل",
    DownloadStatus.PAUSED: "متوقف",
    DownloadStatus.COMPLETED: "مكتمل",
    DownloadStatus.ERROR: "خطأ",
}

ACCENT = QColor("#1f7ae0")
IS_DARK = False


# ====================================================================== icons
def make_icon(kind: str = "app", color: QColor = ACCENT, size: int = 64) -> QIcon:
    """أيقونات مرسومة بالكود حتى لا يحتاج البرنامج ملفات صور."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size
    if kind == "app":
        g = QLinearGradient(0, 0, 0, s)
        g.setColorAt(0, QColor("#3a95ff"))
        g.setColorAt(1, QColor("#0f5bb5"))
        p.setBrush(QBrush(g))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(2, 2, s - 4, s - 4), s * 0.22, s * 0.22)
        p.setBrush(Qt.white)
        arrow = QPolygonF([QPointF(s * .40, s * .18), QPointF(s * .60, s * .18), QPointF(s * .60, s * .48),
                           QPointF(s * .76, s * .48), QPointF(s * .50, s * .74), QPointF(s * .24, s * .48),
                           QPointF(s * .40, s * .48)])
        p.drawPolygon(arrow)
        p.drawRoundedRect(QRectF(s * .22, s * .78, s * .56, s * .07), 2, 2)
    else:
        p.setPen(QPen(color, s * 0.09, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if kind == "add":
            p.drawLine(QPointF(s * .5, s * .2), QPointF(s * .5, s * .8))
            p.drawLine(QPointF(s * .2, s * .5), QPointF(s * .8, s * .5))
        elif kind == "play":
            p.setBrush(color)
            p.drawPolygon(QPolygonF([QPointF(s * .3, s * .2), QPointF(s * .8, s * .5), QPointF(s * .3, s * .8)]))
        elif kind == "pause":
            p.drawLine(QPointF(s * .36, s * .22), QPointF(s * .36, s * .78))
            p.drawLine(QPointF(s * .64, s * .22), QPointF(s * .64, s * .78))
        elif kind == "delete":
            p.drawLine(QPointF(s * .25, s * .25), QPointF(s * .75, s * .75))
            p.drawLine(QPointF(s * .75, s * .25), QPointF(s * .25, s * .75))
        elif kind == "playall":
            p.setBrush(color)
            p.drawPolygon(QPolygonF([QPointF(s * .15, s * .2), QPointF(s * .5, s * .5), QPointF(s * .15, s * .8)]))
            p.drawPolygon(QPolygonF([QPointF(s * .5, s * .2), QPointF(s * .85, s * .5), QPointF(s * .5, s * .8)]))
        elif kind == "stop":
            p.setBrush(color)
            p.drawRoundedRect(QRectF(s * .25, s * .25, s * .5, s * .5), 4, 4)
        elif kind == "clock":
            p.drawEllipse(QRectF(s * .15, s * .15, s * .7, s * .7))
            p.drawLine(QPointF(s * .5, s * .5), QPointF(s * .5, s * .28))
            p.drawLine(QPointF(s * .5, s * .5), QPointF(s * .66, s * .58))
        elif kind == "settings":
            p.drawEllipse(QRectF(s * .32, s * .32, s * .36, s * .36))
            for i in range(8):
                p.save()
                p.translate(s / 2, s / 2)
                p.rotate(i * 45)
                p.drawLine(QPointF(0, -s * .26), QPointF(0, -s * .38))
                p.restore()
        elif kind == "folder":
            p.drawRoundedRect(QRectF(s * .15, s * .3, s * .7, s * .48), 4, 4)
            p.drawLine(QPointF(s * .15, s * .3), QPointF(s * .3, s * .2))
            p.drawLine(QPointF(s * .3, s * .2), QPointF(s * .45, s * .2))
    p.end()
    return QIcon(pm)


# ====================================================================== table model
COLS = ["اسم الملف", "الحجم", "التقدم", "السرعة", "الوقت المتبقي", "الحالة", "تاريخ الإضافة"]


class DownloadsModel(QAbstractTableModel):
    def __init__(self, mgr: DownloadManager):
        super().__init__()
        self.mgr = mgr
        self.ids: list[str] = []
        self.cache: dict[str, tuple] = {}
        self.refresh_rows()

    def refresh_rows(self):
        self.beginResetModel()
        self.ids = sorted(self.mgr.items, key=lambda i: self.mgr.items[i].added, reverse=True)
        self.endResetModel()

    def update_stats(self):
        for iid in self.ids:
            if iid in self.mgr.items:
                self.cache[iid] = self.mgr.stats(iid)
        if self.ids:
            self.dataChanged.emit(self.index(0, 1), self.index(len(self.ids) - 1, len(COLS) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.ids)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return COLS[section]
        return None

    def item_at(self, row: int):
        iid = self.ids[row]
        return self.mgr.items.get(iid)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        it = self.item_at(index.row())
        if it is None:
            return None
        down, size, pct, speed, eta = self.cache.get(it.id, (0, it.size, 0.0, 0.0, -1))
        c = index.column()
        if role == Qt.UserRole:          # للفرز
            return [it.filename.lower(), size, pct, speed, eta, it.status, it.added][c]
        if role == Qt.UserRole + 1:
            return it.id
        if role == Qt.DisplayRole:
            if c == 0:
                return it.filename
            if c == 1:
                return human_size(size)
            if c == 2:
                return pct
            if c == 3:
                return human_size(speed) + "/ث" if it.status == DownloadStatus.DOWNLOADING else ""
            if c == 4:
                return human_time(eta) if it.status == DownloadStatus.DOWNLOADING else ""
            if c == 5:
                txt = STATUS_AR.get(it.status, it.status)
                eng = self.mgr.engines.get(it.id)
                if eng is not None and getattr(eng, "phase", ""):
                    return eng.phase
                return f"{txt}: {it.error}" if it.status == DownloadStatus.ERROR and it.error else txt
            if c == 6:
                return time.strftime("%Y/%m/%d %H:%M", time.localtime(it.added))
        if role == Qt.ToolTipRole and c in (0, 5):
            return f"{it.url}\n{it.path}" + (f"\n{it.error}" if it.error else "")
        if role == Qt.ForegroundRole and c == 5:
            return {DownloadStatus.COMPLETED: QColor("#1a9b4b"), DownloadStatus.ERROR: QColor("#d33"),
                    DownloadStatus.DOWNLOADING: ACCENT}.get(it.status)
        if role == Qt.DecorationRole and c == 0:
            return CAT_ICONS.get(it.category)
        return None


class ProgressDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        pct = index.data(Qt.DisplayRole) or 0.0
        opt = QStyleOptionProgressBar()
        opt.rect = option.rect.adjusted(3, 4, -3, -4)
        opt.minimum, opt.maximum = 0, 1000
        opt.progress = int(pct * 10)
        opt.text = f"{pct:.1f}%"
        opt.textVisible = True
        opt.textAlignment = Qt.AlignCenter
        QApplication.style().drawControl(QStyle.CE_ProgressBar, opt, painter)


class FilterProxy(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.category = "ALL"
        self.text = ""
        self.setSortRole(Qt.UserRole)

    def set_category(self, cat):
        self.category = cat
        self.invalidateFilter()

    def set_text(self, t):
        self.text = t.lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        it = self.sourceModel().item_at(row)
        if it is None:
            return False
        if self.text and self.text not in it.filename.lower():
            return False
        c = self.category
        if c == "ALL":
            return True
        if c == "UNFINISHED":
            return it.status != DownloadStatus.COMPLETED
        if c == "FINISHED":
            return it.status == DownloadStatus.COMPLETED
        if c == "QUEUE":
            return it.status == DownloadStatus.QUEUED
        return it.category == c


# ====================================================================== segment bar
class SegmentBar(QWidget):
    """يرسم أجزاء التحميل كشريط (مثل نافذة التقدم في IDM)."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(26)
        self.size_total = 0
        self.segs = []
        self.setLayoutDirection(Qt.LeftToRight)

    def set_data(self, total, segs):
        self.size_total, self.segs = total, segs
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.fillRect(r, QColor("#2a3340") if IS_DARK else QColor("#e9eef5"))
        if self.size_total > 0:
            w = r.width()
            for st, en, done, active in self.segs:
                x = r.x() + st * w / self.size_total
                dw = done * w / self.size_total
                p.fillRect(QRectF(x, r.y(), dw, r.height()), ACCENT if active else QColor("#5fa8f5"))
                p.setPen(QColor("#1b222c") if IS_DARK else QColor("#ffffff"))
                p.drawLine(QPointF(x, r.y()), QPointF(x, r.bottom()))
        p.setPen(QColor("#4a5668") if IS_DARK else QColor("#b8c4d4"))
        p.drawRect(r)


# ====================================================================== dialogs
class ProbeWorker(QObject):
    done = Signal(object, str)

    def run(self, url, headers):
        def job():
            try:
                if is_media_url(url):
                    self.done.emit(probe_media(url), "")
                else:
                    self.done.emit(probe(url, headers), "")
            except Exception as e:
                self.done.emit(None, re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", ""))
        threading.Thread(target=job, daemon=True).start()


class AddDialog(QDialog):
    """نافذة معلومات الملف قبل التحميل."""

    def __init__(self, mgr: DownloadManager, parent=None, url="", filename="", headers=None, size=-1):
        super().__init__(parent)
        self.mgr = mgr
        self.headers = headers or {}
        self.result_mode = None
        self.size = size
        self.setWindowTitle("إضافة تحميل جديد")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.url_edit = QLineEdit(url)
        self.url_edit.setLayoutDirection(Qt.LeftToRight)
        self.url_edit.setPlaceholderText("https://...")
        self.name_edit = QLineEdit(filename)
        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit()
        btn_dir = QPushButton("...")
        btn_dir.setFixedWidth(36)
        btn_dir.clicked.connect(self.choose_dir)
        dir_row.addWidget(self.dir_edit)
        dir_row.addWidget(btn_dir)
        self.size_lbl = QLabel(human_size(size) if size > 0 else "—")
        self.resume_lbl = QLabel("—")
        self.conn_spin = QSpinBox()
        self.conn_spin.setRange(1, 32)
        self.conn_spin.setValue(mgr.settings.connections)
        self.title_lbl = QLabel()
        self.title_lbl.setWordWrap(True)
        self.quality = QComboBox()
        for key, label in QUALITIES:
            self.quality.addItem(label, key)
        self.playlist_chk = QCheckBox()
        self.minfo = None
        form.addRow("الرابط:", self.url_edit)
        form.addRow("الفيديو:", self.title_lbl)
        form.addRow("الجودة:", self.quality)
        form.addRow("", self.playlist_chk)
        form.addRow("اسم الملف:", self.name_edit)
        form.addRow("حفظ في:", dir_row)
        form.addRow("الحجم:", self.size_lbl)
        form.addRow("دعم الاستكمال:", self.resume_lbl)
        form.addRow("عدد الاتصالات:", self.conn_spin)
        lay.addLayout(form)
        self.form = form

        btns = QHBoxLayout()
        self.btn_now = QPushButton(make_icon("play"), "ابدأ التحميل")
        self.btn_now.setDefault(True)
        self.btn_queue = QPushButton("أضف للطابور")
        self.btn_later = QPushButton("تحميل لاحقاً")
        btn_cancel = QPushButton("إلغاء")
        for b in (self.btn_now, self.btn_queue, self.btn_later):
            btns.addWidget(b)
        btns.addStretch()
        btns.addWidget(btn_cancel)
        lay.addLayout(btns)
        self.btn_now.clicked.connect(lambda: self._accept("now"))
        self.btn_queue.clicked.connect(lambda: self._accept("queue"))
        self.btn_later.clicked.connect(lambda: self._accept("later"))
        btn_cancel.clicked.connect(self.reject)

        self.name_edit.textChanged.connect(self._update_dir)
        self._dir_touched = False
        self.dir_edit.textEdited.connect(lambda *_: setattr(self, "_dir_touched", True))
        self.url_edit.editingFinished.connect(self.start_probe)
        self._worker = ProbeWorker()
        self._worker.done.connect(self._probe_done)
        self._last_probed = ""
        self.is_media = False
        self.quality.currentIndexChanged.connect(self._quality_changed)
        self.playlist_chk.toggled.connect(self._quality_changed)
        self._set_media_mode(False)
        if not filename and url:
            self.name_edit.setText(filename_from_url(url))
        self._update_dir()
        if url:
            self.start_probe()

    def choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "اختر المجلد", self.dir_edit.text())
        if d:
            self.dir_edit.setText(d)
            self._dir_touched = True

    def _update_dir(self):
        if not self._dir_touched:
            self.dir_edit.setText(self.mgr.target_dir_for(self.name_edit.text() or "x"))

    def _set_media_mode(self, on: bool):
        self.is_media = on
        for w in (self.title_lbl, self.quality):
            self.form.setRowVisible(w, on)
        self.form.setRowVisible(self.playlist_chk, on and bool(self.minfo and self.minfo.is_playlist))
        self.form.setRowVisible(self.resume_lbl, not on)
        self.setWindowTitle("تحميل فيديو" if on else "إضافة تحميل جديد")

    def _quality_changed(self, *_):
        if not (self.is_media and self.minfo):
            return
        q = self.quality.currentData()
        title = self.minfo.title
        if self.minfo.is_playlist and not self.playlist_chk.isChecked():
            title = self._single_title() or title
        self.name_edit.setText(media_target_name(title, q))
        if self.minfo.is_playlist:
            self.size_lbl.setText(f"{len(self.minfo.entries)} فيديو" if self.playlist_chk.isChecked() else "—")
        else:
            self.size = self.minfo.estimate_size(q)
            self.size_lbl.setText(("تقريباً " + human_size(self.size)) if self.size > 0 else "غير معروف")

    def _single_title(self):
        m = re.search(r"[?&]v=([\w-]{6,})", self._last_probed)
        if m and self.minfo:
            for e in self.minfo.entries:
                if e["url"] and m.group(1) in e["url"]:
                    return e["title"]
        return None

    def start_probe(self):
        url = self.url_edit.text().strip()
        if not url or url == self._last_probed:
            return
        self._last_probed = url
        self.minfo = None
        self._set_media_mode(is_media_url(url))
        if self.is_media:
            self.title_lbl.setText("جاري جلب معلومات الفيديو...")
            self.btn_now.setEnabled(False)
            self.btn_queue.setEnabled(False)
            self.btn_later.setEnabled(False)
        self.size_lbl.setText("جاري الفحص...")
        self._worker.run(url, self.headers)

    def _probe_done(self, info, err):
        for b in (self.btn_now, self.btn_queue, self.btn_later):
            b.setEnabled(True)
        if info is None:
            self.size_lbl.setText("تعذّر الفحص")
            if self.is_media:
                hint = ""
                if "Sign in" in err or "bot" in err:
                    hint = "\nيوتيوب يطلب تسجيل دخول لهذا الفيديو."
                elif "JavaScript" in err or "n challenge" in err or "Signature" in err:
                    hint = "\nثبّت Deno من الإعدادات ← محرك الفيديو."
                self.title_lbl.setText("⚠ " + err[:200] + hint)
                for b in (self.btn_now, self.btn_queue, self.btn_later):
                    b.setEnabled(False)
            else:
                self.resume_lbl.setText(err[:120])
            return
        if isinstance(info, media.MediaInfo):
            self.minfo = info
            extra = f" — {info.uploader}" if info.uploader else ""
            dur = f"  ({human_time(info.duration)})" if info.duration else ""
            self.title_lbl.setText(f"🎬 {info.title}{extra}{dur}")
            if info.is_playlist:
                self.playlist_chk.setText(f"تحميل قائمة التشغيل كاملة ({len(info.entries)} فيديو)")
                self.playlist_chk.setChecked(not self._single_title())
            self._set_media_mode(True)
            # أعلى جودة متاحة كافتراضي معقول: 1080 إن وُجدت
            if info.heights and info.heights[0] >= 1080:
                self.quality.setCurrentIndex(self.quality.findData("1080"))
            self._quality_changed()
            return
        if not self.name_edit.text() or self.name_edit.text() == filename_from_url(self._last_probed) \
                or self.name_edit.text() == "download":
            self.name_edit.setText(info.filename)
        self.size = info.size
        self.size_lbl.setText(human_size(info.size))
        self.resume_lbl.setText("نعم ✔" if info.resumable else "لا ✘ (اتصال واحد، لا يمكن الاستئناف)")

    def _accept(self, mode):
        url = self.url_edit.text().strip()
        if not re.match(r"^https?://", url, re.I):
            QMessageBox.warning(self, "رابط غير صالح", "الرجاء إدخال رابط يبدأ بـ http أو https")
            return
        if self.is_media and not self.minfo:
            QMessageBox.information(self, "انتظر", "جاري جلب معلومات الفيديو...")
            return
        if not self.name_edit.text().strip():
            self.name_edit.setText(filename_from_url(url))
        self.result_mode = mode
        self.accept()

    def values(self):
        v = dict(url=self.url_edit.text().strip(), filename=self.name_edit.text().strip(),
                 save_dir=self.dir_edit.text().strip(), connections=self.conn_spin.value(),
                 headers=self.headers, size=self.size, kind="http", quality="best", entries=[])
        if self.is_media:
            v["kind"] = "media"
            v["quality"] = self.quality.currentData()
            if self.minfo and self.minfo.is_playlist:
                if self.playlist_chk.isChecked():
                    v["entries"] = self.minfo.entries
                    folder = re.sub(r'[<>:"/\\|?*]', "_", self.minfo.title)[:80]
                    v["save_dir"] = os.path.join(v["save_dir"], folder)
                else:   # فيديو واحد من القائمة
                    v["url"] = re.sub(r"[&?]list=[^&]*", "", v["url"])
        return v


class DetailsDialog(QDialog):
    """نافذة تقدم تحميل واحد مع رسم الأجزاء."""

    def __init__(self, mgr: DownloadManager, item_id: str, parent=None):
        super().__init__(parent)
        self.mgr, self.iid = mgr, item_id
        it = mgr.items[item_id]
        self.setWindowTitle(it.filename)
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        grid = QGridLayout()
        self.lbls = {}
        for r, (k, t) in enumerate([("name", "الملف"), ("url", "الرابط"), ("status", "الحالة"),
                                    ("size", "الحجم"), ("down", "تم تحميل"), ("speed", "السرعة"),
                                    ("eta", "الوقت المتبقي"), ("conns", "الاتصالات النشطة")]):
            grid.addWidget(QLabel(t + ":"), r, 0)
            lbl = QLabel()
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if k == "url":
                lbl.setWordWrap(True)
            grid.addWidget(lbl, r, 1)
            self.lbls[k] = lbl
        lay.addLayout(grid)
        self.pbar = QProgressBar()
        self.pbar.setRange(0, 1000)
        lay.addWidget(self.pbar)
        lay.addWidget(QLabel("أجزاء التحميل:"))
        self.segbar = SegmentBar()
        lay.addWidget(self.segbar)
        row = QHBoxLayout()
        self.btn_toggle = QPushButton()
        self.btn_toggle.clicked.connect(self.toggle)
        self.btn_open = QPushButton("فتح الملف")
        self.btn_open.clicked.connect(lambda: open_path(self.mgr.items[self.iid].path))
        self.btn_folder = QPushButton("فتح المجلد")
        self.btn_folder.clicked.connect(lambda: open_folder(self.mgr.items[self.iid].path))
        btn_close = QPushButton("إغلاق")
        btn_close.clicked.connect(self.close)
        for b in (self.btn_toggle, self.btn_open, self.btn_folder):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(btn_close)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh()

    def toggle(self):
        it = self.mgr.items.get(self.iid)
        if not it:
            return
        if it.status == DownloadStatus.DOWNLOADING:
            self.mgr.pause(self.iid)
        else:
            self.mgr.start(self.iid, force=True)
        self.refresh()

    def refresh(self):
        it = self.mgr.items.get(self.iid)
        if not it:
            self.close()
            return
        down, size, pct, speed, eta = self.mgr.stats(self.iid)
        eng = self.mgr.engines.get(self.iid)
        segs = eng.segments_snapshot() if eng else []
        self.lbls["name"].setText(it.filename)
        self.lbls["url"].setText(it.url[:300])
        phase = getattr(eng, "phase", "") if eng else ""
        self.lbls["status"].setText(phase or (STATUS_AR.get(it.status, it.status) + (f" — {it.error}" if it.error else "")))
        self.lbls["size"].setText(human_size(size))
        self.lbls["down"].setText(f"{human_size(down)}  ({pct:.1f}%)")
        self.lbls["speed"].setText(human_size(speed) + "/ث")
        self.lbls["eta"].setText(human_time(eta))
        self.lbls["conns"].setText(str(sum(1 for s in segs if s[3])))
        self.pbar.setValue(int(pct * 10))
        self.segbar.set_data(size, segs)
        done = it.status == DownloadStatus.COMPLETED
        self.btn_toggle.setEnabled(not done)
        self.btn_toggle.setText("إيقاف مؤقت" if it.status == DownloadStatus.DOWNLOADING else "استئناف")
        self.btn_open.setEnabled(done)


class SettingsDialog(QDialog):
    def __init__(self, s: Settings, parent=None):
        super().__init__(parent)
        self.s = s
        self.setWindowTitle("الإعدادات")
        self.setMinimumWidth(520)
        tabs = QTabWidget()
        # عام
        w1 = QWidget()
        f1 = QFormLayout(w1)
        row = QHBoxLayout()
        self.dir_edit = QLineEdit(s.download_dir)
        b = QPushButton("...")
        b.setFixedWidth(36)
        b.clicked.connect(self._choose)
        row.addWidget(self.dir_edit)
        row.addWidget(b)
        f1.addRow("مجلد التحميل الافتراضي:", row)
        self.cat_chk = QCheckBox("تصنيف الملفات في مجلدات فرعية (فيديو، برامج، مضغوطة...)")
        self.cat_chk.setChecked(s.use_category_folders)
        f1.addRow(self.cat_chk)
        self.clip_chk = QCheckBox("مراقبة الحافظة والتقاط روابط التحميل المنسوخة")
        self.clip_chk.setChecked(s.monitor_clipboard)
        f1.addRow(self.clip_chk)
        self.min_chk = QCheckBox("التشغيل مصغراً في شريط المهام")
        self.min_chk.setChecked(s.start_minimized)
        f1.addRow(self.min_chk)
        self.auto_chk = QCheckBox("تشغيل TurboDM تلقائياً مع بدء ويندوز")
        self.auto_chk.setChecked(s.start_with_windows or system.is_autostart())
        f1.addRow(self.auto_chk)
        self.theme = QComboBox()
        for key, label in (("system", "حسب إعداد ويندوز"), ("light", "فاتح"), ("dark", "داكن")):
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(s.theme)))
        f1.addRow("المظهر:", self.theme)
        tabs.addTab(w1, "عام")
        # الاتصال
        w2 = QWidget()
        f2 = QFormLayout(w2)
        self.par = QSpinBox()
        self.par.setRange(1, 20)
        self.par.setValue(s.max_parallel)
        self.conns = QSpinBox()
        self.conns.setRange(1, 32)
        self.conns.setValue(s.connections)
        self.limit = QSpinBox()
        self.limit.setRange(0, 10_000_000)
        self.limit.setSuffix(" KB/ث")
        self.limit.setSpecialValueText("بلا حد")
        self.limit.setValue(s.speed_limit_kb)
        f2.addRow("أقصى عدد تحميلات متزامنة:", self.par)
        f2.addRow("عدد الاتصالات لكل ملف:", self.conns)
        f2.addRow("حد السرعة الكلي:", self.limit)
        tabs.addTab(w2, "الاتصال")
        # المتصفح
        w3 = QWidget()
        f3 = QFormLayout(w3)
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(s.browser_port)
        self.exts = QPlainTextEdit(s.capture_exts)
        self.exts.setLayoutDirection(Qt.LeftToRight)
        self.exts.setMaximumHeight(90)
        f3.addRow("منفذ الربط مع الإضافة:", self.port)
        f3.addRow("الامتدادات التي تُلتقط تلقائياً:", self.exts)
        f3.addRow(QLabel("ملاحظة: تغيير المنفذ يحتاج إعادة تشغيل البرنامج وتعديله في الإضافة."))
        tabs.addTab(w3, "المتصفح")
        tabs.addTab(self._media_tab(), "محرك الفيديو")
        tabs.addTab(self._update_tab(), "التحديثات")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("حفظ")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _choose(self):
        d = QFileDialog.getExistingDirectory(self, "اختر المجلد", self.dir_edit.text())
        if d:
            self.dir_edit.setText(d)

    # ---------- تبويب يوتيوب ومواقع الفيديو
    def _media_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        self.ytdlp_lbl = QLabel()
        self.ff_lbl = QLabel()
        self.deno_lbl = QLabel()
        f.addRow("محرك الفيديو yt-dlp:", self.ytdlp_lbl)
        f.addRow("دمج الصوت والصورة FFmpeg:", self.ff_lbl)
        f.addRow("مشغّل يوتيوب Deno:", self.deno_lbl)
        row = QHBoxLayout()
        self.btn_deno = QPushButton("تثبيت Deno")
        self.btn_deno.clicked.connect(self._install_deno)
        self.btn_upd = QPushButton("تحديث yt-dlp")
        self.btn_upd.clicked.connect(self._update_ytdlp)
        btn_chk = QPushButton("إعادة الفحص")
        btn_chk.clicked.connect(self._refresh_media)
        row.addWidget(self.btn_deno)
        row.addWidget(self.btn_upd)
        row.addWidget(btn_chk)
        f.addRow(row)
        note = QLabel("يوتيوب يغيّر نظامه باستمرار؛ لو التحميل منه وقف فجأة اضغط «تحديث yt-dlp».\n"
                      "المواقع المدعومة: يوتيوب، فيسبوك، إنستجرام، تيك توك، X، فيميو، ساوند كلاود وغيرها.")
        note.setWordWrap(True)
        f.addRow(note)
        self._refresh_media()
        return w

    def _update_tab(self):
        s = self.s
        w = QWidget()
        f = QFormLayout(w)
        f.addRow("النسخة الحالية:", QLabel(__version__ + ("  (exe)" if updater.is_frozen() else "")))
        self.repo_edit = QLineEdit(s.update_repo)
        self.repo_edit.setLayoutDirection(Qt.LeftToRight)
        self.repo_edit.setPlaceholderText("username/TurboDM")
        f.addRow("مستودع GitHub:", self.repo_edit)
        self.chk_upd = QCheckBox("فحص وجود نسخة جديدة من البرنامج عند التشغيل (مرة يومياً)")
        self.chk_upd.setChecked(s.auto_check_updates)
        f.addRow(self.chk_upd)
        self.chk_yt = QCheckBox("تحديث محرك الفيديو (yt-dlp) تلقائياً كل 3 أيام")
        self.chk_yt.setChecked(s.auto_update_ytdlp)
        self.chk_yt.setEnabled(not updater.is_frozen())
        f.addRow(self.chk_yt)
        btn = QPushButton("فحص التحديثات الآن")
        btn.clicked.connect(self._check_now)
        f.addRow(btn)
        note = QLabel("التحديث ينزل من صفحة Releases في مستودعك على GitHub ويُثبَّت تلقائياً، "
                      "والتحميلات والإعدادات لا تتأثر.")
        note.setWordWrap(True)
        f.addRow(note)
        return w

    def _check_now(self):
        self.s.update_repo = updater.normalize_repo(self.repo_edit.text())
        win = self.parent()
        if hasattr(win, "check_updates"):
            win.check_updates(manual=True)

    def _refresh_media(self):
        ok, bad = "✔ ", "✘ "
        if media.HAVE_YTDLP:
            self.ytdlp_lbl.setText(ok + media.yt_dlp.version.__version__)
        else:
            self.ytdlp_lbl.setText(bad + "غير مثبت (pip install yt-dlp[default])")
        ff = media.ffmpeg_path()
        self.ff_lbl.setText(ok + "موجود" if ff else bad + "غير موجود — الجودة ستكون محدودة (غالباً 720p)")
        d = media.deno_path()
        self.deno_lbl.setText(ok + "موجود" if d else bad + "غير مثبت — بعض فيديوهات يوتيوب ستفشل")
        self.btn_deno.setVisible(not d)

    def _install_deno(self):
        if not sys.platform.startswith("win"):
            QMessageBox.information(self, "Deno", "ثبّته من deno.com")
            return
        cmd = " ".join(media.install_deno_command())
        subprocess.Popen(["cmd", "/c", "start", "تثبيت Deno", "cmd", "/k", cmd])
        QMessageBox.information(self, "Deno", "فُتحت نافذة التثبيت. بعد انتهائها اضغط «إعادة الفحص».")

    def _update_ytdlp(self):
        self.btn_upd.setEnabled(False)
        self.btn_upd.setText("جاري التحديث...")
        holder = {}

        def job():
            holder["r"] = media.update_ytdlp()
        t = threading.Thread(target=job, daemon=True)
        t.start()

        def check():
            if t.is_alive():
                return QTimer.singleShot(500, check)
            self.btn_upd.setEnabled(True)
            self.btn_upd.setText("تحديث yt-dlp")
            ok, msg = holder.get("r", (False, ""))
            (QMessageBox.information if ok else QMessageBox.warning)(self, "تحديث yt-dlp", msg)
        QTimer.singleShot(500, check)

    def save(self):
        s = self.s
        s.download_dir = self.dir_edit.text().strip() or s.download_dir
        s.use_category_folders = self.cat_chk.isChecked()
        s.monitor_clipboard = self.clip_chk.isChecked()
        s.start_minimized = self.min_chk.isChecked()
        s.start_with_windows = self.auto_chk.isChecked()
        system.set_autostart(s.start_with_windows)
        s.update_repo = updater.normalize_repo(self.repo_edit.text())
        s.auto_check_updates = self.chk_upd.isChecked()
        s.auto_update_ytdlp = self.chk_yt.isChecked()
        s.theme = self.theme.currentData()
        apply_theme(QApplication.instance(), s.theme)
        s.max_parallel = self.par.value()
        s.connections = self.conns.value()
        s.speed_limit_kb = self.limit.value()
        s.browser_port = self.port.value()
        s.capture_exts = " ".join(self.exts.toPlainText().replace(",", " ").split()).lower()
        s.save()
        self.accept()


class ScheduleDialog(QDialog):
    def __init__(self, s: Settings, parent=None):
        super().__init__(parent)
        self.s = s
        self.setWindowTitle("الجدولة")
        lay = QVBoxLayout(self)
        g = QGroupBox("تشغيل الطابور تلقائياً")
        g.setCheckable(True)
        g.setChecked(s.schedule_enabled)
        f = QFormLayout(g)
        self.start = QTimeEdit(QTime.fromString(s.schedule_start or "02:00", "HH:mm"))
        self.start.setDisplayFormat("HH:mm")
        self.stop_chk = QCheckBox("إيقاف في الساعة:")
        self.stop_chk.setChecked(bool(s.schedule_stop))
        self.stop = QTimeEdit(QTime.fromString(s.schedule_stop or "08:00", "HH:mm"))
        self.stop.setDisplayFormat("HH:mm")
        f.addRow("بدء التحميل في الساعة:", self.start)
        f.addRow(self.stop_chk, self.stop)
        self.group = g
        lay.addWidget(g)
        self.shut = QCheckBox("إيقاف تشغيل الجهاز بعد انتهاء كل التحميلات")
        self.shut.setChecked(s.shutdown_when_done)
        lay.addWidget(self.shut)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("حفظ")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def save(self):
        s = self.s
        s.schedule_enabled = self.group.isChecked()
        s.schedule_start = self.start.time().toString("HH:mm")
        s.schedule_stop = self.stop.time().toString("HH:mm") if self.stop_chk.isChecked() else ""
        s.shutdown_when_done = self.shut.isChecked()
        s.save()
        self.accept()


class _Bg(QObject):
    done = Signal(object, object)


_bg_refs = set()


def run_bg(fn, on_done):
    """تشغيل دالة في خيط خلفي واستدعاء on_done(result) في خيط الواجهة."""
    b = _Bg()
    _bg_refs.add(b)

    def finish(res, cb):
        _bg_refs.discard(b)
        cb(res)
    b.done.connect(finish)
    threading.Thread(target=lambda: b.done.emit(fn(), on_done), daemon=True).start()


class RefreshDialog(QDialog):
    """تجديد رابط تحميل منتهي الصلاحية."""

    def __init__(self, mgr, item_id, parent=None):
        super().__init__(parent)
        self.mgr, self.iid = mgr, item_id
        it = mgr.items[item_id]
        self.setWindowTitle("تحديث رابط التحميل")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        info = QLabel(f"<div><b>{it.filename}</b></div>"
                      f"<div dir='rtl'>تم تحميل: {human_size(mgr.stats(item_id)[0])} "
                      f"من {human_size(it.size)}</div><br>"
                      "<div dir='rtl'>الصق الرابط الجديد هنا، <b>أو</b> افتح صفحة التحميل في المتصفح واضغط زر التحميل "
                      "من جديد وسيلتقطه البرنامج تلقائياً ويكمل من حيث توقف.</div>")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.edit = QLineEdit()
        self.edit.setLayoutDirection(Qt.LeftToRight)
        self.edit.setPlaceholderText("https://...")
        lay.addWidget(self.edit)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        self.ok = QPushButton("تحديث ومتابعة التحميل")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.apply)
        cancel = QPushButton("إلغاء")
        cancel.clicked.connect(self.reject)
        row.addWidget(self.ok)
        row.addStretch()
        row.addWidget(cancel)
        lay.addLayout(row)
        mgr.awaiting_refresh = item_id          # الرابط القادم من المتصفح يذهب لهذا العنصر
        self.finished.connect(lambda *_: setattr(mgr, "awaiting_refresh", None))

    def apply(self, url=None, headers=None):
        url = (url or self.edit.text()).strip()
        if not re.match(r"^https?://", url, re.I):
            self.msg.setText("⚠ أدخل رابطاً صحيحاً")
            return
        self.edit.setText(url)
        self.ok.setEnabled(False)
        self.msg.setText("جاري التحقق من الرابط الجديد...")

        def done(err):
            self.ok.setEnabled(True)
            if err:
                self.msg.setText("⚠ " + err)
            else:
                self.accept()
        run_bg(lambda: self.mgr.refresh_url(self.iid, url, headers), done)


class UpdateDialog(QDialog):
    """نسخة جديدة متاحة: عرض الملاحظات، التنزيل، ثم التثبيت وإعادة التشغيل."""

    def __init__(self, mgr, info, parent=None):
        super().__init__(parent)
        self.mgr, self.info, self.dl = mgr, info, None
        self.setWindowTitle("تحديث جديد متاح")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<h3>TurboDM {info.version} متاح</h3>نسختك الحالية: {__version__}"))
        notes = QPlainTextEdit(info.notes or "تحسينات وإصلاحات.")
        notes.setReadOnly(True)
        notes.setMaximumHeight(170)
        lay.addWidget(QLabel("الجديد في هذه النسخة:"))
        lay.addWidget(notes)
        self.pbar = QProgressBar()
        self.pbar.setRange(0, 1000)
        self.pbar.hide()
        lay.addWidget(self.pbar)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        self.btn_go = QPushButton("تحديث الآن")
        self.btn_go.setDefault(True)
        self.btn_go.clicked.connect(self.start)
        self.btn_later = QPushButton("لاحقاً")
        self.btn_later.clicked.connect(self.reject)
        self.btn_skip = QPushButton("تخطي هذه النسخة")
        self.btn_skip.clicked.connect(self.skip)
        row.addWidget(self.btn_go)
        row.addStretch()
        row.addWidget(self.btn_skip)
        row.addWidget(self.btn_later)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)

    def skip(self):
        self.mgr.settings.skipped_version = self.info.version
        self.mgr.settings.save()
        self.reject()

    def start(self):
        from .engine import SegmentedDownload
        target = updater.download_target(self.info)
        for p in (target, target + ".part", target + ".tdm.json"):
            try:
                os.remove(p)
            except OSError:
                pass
        self.btn_go.setEnabled(False)
        self.btn_skip.setEnabled(False)
        self.pbar.show()
        self.msg.setText("جاري تنزيل التحديث...")
        self.dl = SegmentedDownload(self.info.url, target, connections=4)
        self.dl.start()
        self.timer.start(300)

    def poll(self):
        d = self.dl
        self.pbar.setValue(int(d.progress * 10))
        if d.status == DownloadStatus.DOWNLOADING or d.is_running:
            return
        self.timer.stop()
        if d.status != DownloadStatus.COMPLETED:
            self.msg.setText("⚠ فشل التنزيل: " + (d.error or "خطأ غير معروف"))
            self.btn_go.setEnabled(True)
            return
        self.msg.setText("جاري التثبيت... سيُغلق البرنامج ويعيد فتح نفسه.")
        QApplication.processEvents()
        try:
            updater.prepare_and_launch(d.target)
        except Exception as e:
            self.msg.setText("⚠ " + str(e))
            self.btn_go.setEnabled(True)
            return
        win = self.parent()
        QTimer.singleShot(300, win.quit_app if hasattr(win, "quit_app") else QApplication.quit)


# ====================================================================== helpers
def open_path(path):
    if os.path.exists(path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def open_folder(path):
    if sys.platform.startswith("win") and os.path.exists(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


class BridgeSignal(QObject):
    received = Signal(dict)


CAT_ICONS: dict = {}

# ====================================================================== main window
class MainWindow(QMainWindow):
    def __init__(self, mgr: DownloadManager):
        super().__init__()
        self.mgr = mgr
        self.setWindowTitle(f"TurboDM {__version__} — مدير التحميل")
        self.setWindowIcon(make_icon("app"))
        self.resize(1100, 620)
        self._details: dict[str, DetailsDialog] = {}
        self._really_quit = False
        self._last_clip = ""

        for key in CATEGORIES:
            CAT_ICONS[key] = make_icon("folder", QColor("#d9a520"), 32)

        # ---------- toolbar
        tb = QToolBar("الأدوات")
        tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        tb.setMovable(False)
        self.addToolBar(tb)

        def act(text, icon, slot, shortcut=None):
            a = QAction(make_icon(icon), text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(shortcut)
            tb.addAction(a)
            return a

        act("إضافة رابط", "add", lambda: self.show_add(), "Ctrl+N")
        tb.addSeparator()
        act("استئناف", "play", self.resume_selected)
        act("إيقاف", "pause", self.pause_selected)
        act("حذف", "delete", lambda: self.delete_selected(False), "Delete")
        tb.addSeparator()
        act("بدء الطابور", "playall", self.mgr.start_all)
        act("إيقاف الكل", "stop", self.mgr.stop_all)
        tb.addSeparator()
        act("الجدولة", "clock", self.show_schedule)
        act("الإعدادات", "settings", self.show_settings)
        spacer = QWidget()
        spacer.setObjectName("spacer")
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍 بحث...")
        self.search.setMaximumWidth(220)
        tb.addWidget(self.search)

        # ---------- categories tree
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMaximumWidth(210)
        root = QTreeWidgetItem(self.tree, ["كل التحميلات"])
        root.setData(0, Qt.UserRole, "ALL")
        for key, (ar, _) in CATEGORIES.items():
            ch = QTreeWidgetItem(root, [ar])
            ch.setData(0, Qt.UserRole, key)
            ch.setIcon(0, CAT_ICONS[key])
        for key, ar in (("UNFINISHED", "غير مكتملة"), ("FINISHED", "مكتملة"), ("QUEUE", "الطابور")):
            n = QTreeWidgetItem(self.tree, [ar])
            n.setData(0, Qt.UserRole, key)
        self.tree.expandAll()
        self.tree.setCurrentItem(root)

        # ---------- table
        self.model = DownloadsModel(mgr)
        self.proxy = FilterProxy()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(2, ProgressDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.context_menu)
        self.table.doubleClicked.connect(self.on_double_click)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 95), (2, 150), (3, 100), (4, 100), (5, 120), (6, 130)):
            self.table.setColumnWidth(c, w)
        self.table.sortByColumn(6, Qt.DescendingOrder)

        split = QSplitter()
        split.addWidget(self.tree)
        split.addWidget(self.table)
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)

        self.tree.currentItemChanged.connect(
            lambda cur, _: cur and self.proxy.set_category(cur.data(0, Qt.UserRole)))
        self.search.textChanged.connect(self.proxy.set_text)

        # ---------- status bar
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.status_lbl = QLabel()
        sb.addWidget(self.status_lbl)
        self.bridge_lbl = QLabel()
        sb.addPermanentWidget(self.bridge_lbl)

        # ---------- tray
        self.tray = QSystemTrayIcon(make_icon("app"), self)
        self.tray.setToolTip("TurboDM")
        m = QMenu()
        m.addAction("إظهار النافذة", self.show_normal)
        m.addAction("إضافة رابط", lambda: self.show_add())
        m.addSeparator()
        m.addAction("خروج", self.quit_app)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: r == QSystemTrayIcon.Trigger and self.show_normal())
        self.tray.show()

        # ---------- browser bridge
        self.bridge_signal = BridgeSignal()
        self.bridge_signal.received.connect(self.on_browser_link)
        self.bridge = BrowserBridge(mgr.settings.browser_port, self.bridge_signal.received.emit)
        if self.bridge.start():
            self.bridge_lbl.setText(f"🟢 الربط مع المتصفح يعمل (منفذ {mgr.settings.browser_port})")
        else:
            self.bridge_lbl.setText("🔴 تعذّر تشغيل الربط مع المتصفح (المنفذ مستخدم)")

        # ---------- clipboard
        QGuiApplication.clipboard().dataChanged.connect(self.on_clipboard)

        # ---------- manager events + timer
        mgr.listeners.append(self.on_mgr_event)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.on_tick)
        self.timer.start(500)

        # ---------- تحديثات تلقائية بعد بدء التشغيل بقليل
        QTimer.singleShot(15_000, lambda: self.check_updates(manual=False))
        QTimer.singleShot(25_000, self.auto_update_ytdlp)

    # ----------------------------------------------------- updates
    def check_updates(self, manual: bool = False):
        s = self.mgr.settings
        if not s.update_repo:
            if manual:
                QMessageBox.information(self, "التحديثات", "اكتب اسم مستودع GitHub الخاص بالبرنامج أولاً.")
            return
        if not manual and (not s.auto_check_updates or time.time() - s.last_update_check < 86400):
            return

        def done(res):
            s.last_update_check = time.time()
            s.save()
            if isinstance(res, Exception):
                if manual:
                    QMessageBox.warning(self, "التحديثات", f"تعذّر الفحص: {res}")
                return
            if res is None:
                if manual:
                    QMessageBox.information(self, "التحديثات", f"أنت تستخدم أحدث نسخة ({__version__}) ✔")
                return
            if not manual and res.version == s.skipped_version:
                return
            UpdateDialog(self.mgr, res, self).exec()

        def job():
            try:
                return updater.check(s.update_repo)
            except Exception as e:
                return e
        run_bg(job, done)

    def auto_update_ytdlp(self):
        s = self.mgr.settings
        if updater.is_frozen() or not s.auto_update_ytdlp or not media.HAVE_YTDLP:
            return
        if time.time() - s.last_ytdlp_update < 3 * 86400:
            return

        def done(res):
            ok, msg = res
            if ok:
                s.last_ytdlp_update = time.time()
                s.save()
                if "أعد تشغيل" in msg:
                    self.tray.showMessage("تحديث محرك الفيديو", "تم تحديث yt-dlp. سيُستخدم بعد إعادة تشغيل البرنامج.",
                                          QSystemTrayIcon.Information, 5000)
        run_bg(media.update_ytdlp, done)

    # ----------------------------------------------------- selection helpers
    def selected_ids(self):
        ids = []
        for idx in self.table.selectionModel().selectedRows():
            src = self.proxy.mapToSource(idx)
            ids.append(self.model.ids[src.row()])
        return ids

    def resume_selected(self):
        for i in self.selected_ids():
            self.mgr.start(i, force=True)

    def pause_selected(self):
        for i in self.selected_ids():
            self.mgr.pause(i)

    def delete_selected(self, with_file: bool):
        ids = self.selected_ids()
        if not ids:
            return
        msg = f"حذف {len(ids)} تحميل من القائمة" + (" مع حذف الملفات من الجهاز" if with_file else "") + "؟"
        if QMessageBox.question(self, "تأكيد الحذف", msg) != QMessageBox.Yes:
            return
        for i in ids:
            self.mgr.remove(i, delete_file=with_file)
        self.model.refresh_rows()

    def context_menu(self, pos):
        ids = self.selected_ids()
        if not ids:
            return
        it = self.mgr.items[ids[0]]
        m = QMenu(self)
        if it.status == DownloadStatus.COMPLETED:
            m.addAction("فتح الملف", lambda: open_path(it.path))
        m.addAction("فتح المجلد", lambda: open_folder(it.path))
        m.addSeparator()
        m.addAction("استئناف", self.resume_selected)
        m.addAction("إيقاف مؤقت", self.pause_selected)
        if it.status != DownloadStatus.COMPLETED:
            m.addAction("تحديث الرابط (رابط منتهي)...", lambda: self.show_refresh(ids[0]))
        m.addAction("إعادة التحميل من البداية", lambda: [self.mgr.redownload(i) for i in ids])
        m.addAction("التفاصيل والأجزاء", lambda: self.show_details(ids[0]))
        m.addSeparator()
        m.addAction("نسخ الرابط", lambda: QGuiApplication.clipboard().setText(it.url))
        m.addSeparator()
        m.addAction("حذف من القائمة", lambda: self.delete_selected(False))
        m.addAction("حذف مع الملف", lambda: self.delete_selected(True))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def on_double_click(self, idx):
        iid = self.model.ids[self.proxy.mapToSource(idx).row()]
        it = self.mgr.items.get(iid)
        if it and it.status == DownloadStatus.COMPLETED:
            open_path(it.path)
        else:
            self.show_details(iid)

    # ----------------------------------------------------- dialogs
    def show_add(self, url="", filename="", headers=None, size=-1):
        if not url:
            clip = QGuiApplication.clipboard().text().strip()
            if re.match(r"^https?://\S+$", clip):
                url = clip
        dlg = AddDialog(self.mgr, self, url, filename, headers, size)
        dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        if dlg.exec() == QDialog.Accepted:
            v = dlg.values()
            mode = dlg.result_mode
            if v["entries"]:      # قائمة تشغيل: كل فيديو عنصر مستقل في الطابور
                for e in v["entries"]:
                    self.mgr.add(e["url"], media_target_name(e["title"], v["quality"]), v["save_dir"],
                                 v["headers"], start_now=False, connections=v["connections"],
                                 later=(mode == "later"), kind="media", quality=v["quality"])
                if mode == "now":
                    self.mgr.queue_running = True
                self.model.refresh_rows()
                return
            it = self.mgr.add(v["url"], v["filename"], v["save_dir"], v["headers"],
                              start_now=(mode == "now"),
                              connections=v["connections"], size=v["size"],
                              later=(mode == "later"), kind=v["kind"], quality=v["quality"])
            self.model.refresh_rows()
            if mode == "now":
                self.show_details(it.id)

    def show_details(self, iid):
        d = self._details.get(iid)
        if d is None or not d.isVisible():
            d = DetailsDialog(self.mgr, iid, self)
            self._details[iid] = d
        d.show()
        d.raise_()
        d.activateWindow()

    def show_settings(self):
        if SettingsDialog(self.mgr.settings, self).exec() == QDialog.Accepted:
            self.mgr.apply_settings()

    def show_schedule(self):
        ScheduleDialog(self.mgr.settings, self).exec()

    def show_refresh(self, iid):
        self._refresh_dlg = RefreshDialog(self.mgr, iid, self)
        self._refresh_dlg.show()
        self._refresh_dlg.raise_()

    # ----------------------------------------------------- integrations
    def on_browser_link(self, d: dict):
        headers = {}
        if d.get("referrer"):
            headers["Referer"] = d["referrer"]
        if d.get("cookies"):
            headers["Cookie"] = d["cookies"]
        if d.get("userAgent"):
            headers["User-Agent"] = d["userAgent"]
        name = d.get("filename") or filename_from_url(d["url"])
        name = os.path.basename(name.replace("\\", "/"))
        size = d.get("size", -1)

        # 1) نافذة "تحديث الرابط" مفتوحة → الرابط لها مباشرة
        dlg = getattr(self, "_refresh_dlg", None)
        if self.mgr.awaiting_refresh and dlg is not None and dlg.isVisible():
            dlg.raise_()
            dlg.activateWindow()
            dlg.apply(d["url"], headers)
            return
        # 2) نفس اسم (وحجم) تحميل متوقف أو فاشل → اسأل هل هو رابط جديد له
        cand = self.mgr.find_refresh_candidate(name, size)
        if cand is not None:
            self.show_normal()
            ans = QMessageBox.question(
                self, "رابط جديد لتحميل موجود؟",
                f"الملف «{cand.filename}» موجود في القائمة ولم يكتمل.\n\n"
                "هل تريد استخدام هذا الرابط الجديد لإكمال تحميله من حيث توقف؟\n"
                "(اختر «لا» لإضافته كتحميل جديد)")
            if ans == QMessageBox.Yes:
                def done(err, c=cand):
                    if err:
                        QMessageBox.warning(self, "تعذّر تحديث الرابط", err)
                    else:
                        self.tray.showMessage("تم تحديث الرابط", c.filename, QSystemTrayIcon.Information, 3000)
                run_bg(lambda: self.mgr.refresh_url(cand.id, d["url"], headers), done)
                return
        self.show_add(d["url"], name, headers, size)

    def on_clipboard(self):
        if not self.mgr.settings.monitor_clipboard:
            return
        text = QGuiApplication.clipboard().text().strip()
        if not text or text == self._last_clip or not re.match(r"^https?://\S+$", text):
            return
        self._last_clip = text
        exts = set(self.mgr.settings.capture_exts.split())
        path = text.split("?")[0].split("#")[0]
        ext = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
        if ext in exts or is_media_url(text):
            self.show_add(text)

    # ----------------------------------------------------- manager events
    def on_mgr_event(self, event, item):
        if event == "completed" and item:
            self.tray.showMessage("اكتمل التحميل", item.filename, QSystemTrayIcon.Information, 5000)
        elif event == "changed" and item and item.status == DownloadStatus.ERROR:
            self.tray.showMessage("فشل التحميل", f"{item.filename}\n{item.error}", QSystemTrayIcon.Warning, 5000)
        elif event == "schedule_started":
            self.tray.showMessage("الجدولة", "بدأ تشغيل طابور التحميل", QSystemTrayIcon.Information, 4000)
        elif event == "all_done_shutdown":
            self.mgr.settings.shutdown_when_done = False
            self.mgr.settings.save()
            self.mgr.shutdown_computer()
            self.tray.showMessage("إيقاف التشغيل", "اكتملت التحميلات، سيتم إيقاف الجهاز خلال دقيقة",
                                  QSystemTrayIcon.Warning, 10000)

    def on_tick(self):
        before = set(self.mgr.items)
        self.mgr.tick()
        if set(self.mgr.items) != before or len(self.model.ids) != len(self.mgr.items):
            self.model.refresh_rows()
        self.model.update_stats()
        active = [i for i in self.mgr.items.values() if i.status == DownloadStatus.DOWNLOADING]
        total_speed = sum(self.model.cache.get(i.id, (0, 0, 0, 0, 0))[3] for i in active)
        txt = f"نشطة: {len(active)}   |   السرعة الكلية: {human_size(total_speed)}/ث"
        if self.mgr.settings.speed_limit_kb:
            txt += f"   |   حد السرعة: {self.mgr.settings.speed_limit_kb} KB/ث"
        if self.mgr.settings.schedule_enabled:
            txt += f"   |   ⏰ مجدول {self.mgr.settings.schedule_start}"
        self.status_lbl.setText(txt)
        self.tray.setToolTip(f"TurboDM\n{txt}")

    # ----------------------------------------------------- window / quit
    def show_normal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        if self._really_quit or not QSystemTrayIcon.isSystemTrayAvailable():
            self._shutdown()
            e.accept()
        else:
            e.ignore()
            self.hide()
            self.tray.showMessage("TurboDM", "البرنامج يعمل في الخلفية. للخروج: زر يمين على الأيقونة ← خروج",
                                  QSystemTrayIcon.Information, 3000)

    def quit_app(self):
        self._really_quit = True
        self.close()
        QApplication.quit()

    def _shutdown(self):
        if getattr(self, "_down", False):
            return
        self._down = True
        self.timer.stop()
        self.bridge.stop()
        self.mgr.shutdown()
        self.tray.hide()


STYLE = """
QMainWindow, QDialog { background: #f6f8fb; }
QToolBar { background: #ffffff; border-bottom: 1px solid #dfe5ee; spacing: 6px; padding: 4px; }
QToolButton { padding: 4px 8px; border-radius: 6px; }
QToolButton:hover { background: #e8f1fd; }
QTreeWidget { background: #ffffff; border: 1px solid #dfe5ee; font-size: 10pt; }
QTableView { background: #ffffff; border: 1px solid #dfe5ee; gridline-color: #eef1f5;
             selection-background-color: #cfe3fb; selection-color: #111; alternate-background-color: #fafcff; }
QHeaderView::section { background: #f0f3f8; padding: 5px; border: none; border-bottom: 1px solid #dfe5ee; font-weight: bold; }
QPushButton { padding: 6px 14px; border-radius: 6px; background: #ffffff; border: 1px solid #c9d3e0; }
QPushButton:default { background: #1f7ae0; color: white; border: none; }
QPushButton:hover { border-color: #1f7ae0; }
QLineEdit, QSpinBox, QTimeEdit, QPlainTextEdit { padding: 4px; border: 1px solid #c9d3e0; border-radius: 5px; background: white; }
QProgressBar { border: 1px solid #c9d3e0; border-radius: 5px; text-align: center; background: #eef2f7; }
QProgressBar::chunk { background: #1f7ae0; border-radius: 4px; }
"""


DARK_STYLE = """
QMainWindow, QDialog, QWidget { background: #1b222c; color: #e6ebf2; }
QToolBar { background: #232c38; border-bottom: 1px solid #323d4c; spacing: 6px; padding: 4px; }
QToolButton { padding: 4px 8px; border-radius: 6px; color: #e6ebf2; }
QToolButton:hover { background: #2d3a4c; }
QTreeWidget { background: #212934; border: 1px solid #323d4c; font-size: 10pt; color: #e6ebf2; }
QTreeWidget::item:selected { background: #2b5d99; }
QTableView { background: #212934; border: 1px solid #323d4c; gridline-color: #2a3340; color: #e6ebf2;
             selection-background-color: #2b5d99; selection-color: #ffffff; alternate-background-color: #252e3a; }
QHeaderView::section { background: #28313d; color: #cfd8e3; padding: 5px; border: none; border-bottom: 1px solid #323d4c; font-weight: bold; }
QPushButton { padding: 6px 14px; border-radius: 6px; background: #2a3340; color: #e6ebf2; border: 1px solid #3c4858; }
QPushButton:default { background: #1f7ae0; color: white; border: none; }
QPushButton:hover { border-color: #3a95ff; }
QPushButton:disabled { color: #6b7686; }
QLineEdit, QSpinBox, QTimeEdit, QPlainTextEdit, QComboBox { padding: 4px; border: 1px solid #3c4858; border-radius: 5px; background: #151b23; color: #e6ebf2; }
QComboBox QAbstractItemView { background: #212934; color: #e6ebf2; selection-background-color: #2b5d99; }
QProgressBar { border: 1px solid #3c4858; border-radius: 5px; text-align: center; background: #151b23; color: #e6ebf2; }
QProgressBar::chunk { background: #1f7ae0; border-radius: 4px; }
QTabWidget::pane { border: 1px solid #323d4c; }
QTabBar::tab { background: #232c38; color: #cfd8e3; padding: 6px 12px; border: 1px solid #323d4c; }
QTabBar::tab:selected { background: #1b222c; color: #ffffff; }
QGroupBox { border: 1px solid #323d4c; border-radius: 6px; margin-top: 10px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; padding: 0 6px; }
QMenu { background: #232c38; color: #e6ebf2; border: 1px solid #323d4c; }
QMenu::item:selected { background: #2b5d99; }
QStatusBar { background: #232c38; color: #cfd8e3; }
QLabel { background: transparent; }
QCheckBox { background: transparent; }
QWidget#spacer { background: transparent; }
"""


def _dark_palette():
    from PySide6.QtGui import QPalette
    pal = QPalette()
    for role, col in ((QPalette.Window, "#1b222c"), (QPalette.WindowText, "#e6ebf2"),
                      (QPalette.Base, "#151b23"), (QPalette.AlternateBase, "#252e3a"),
                      (QPalette.Text, "#e6ebf2"), (QPalette.Button, "#2a3340"),
                      (QPalette.ButtonText, "#e6ebf2"), (QPalette.Highlight, "#2b5d99"),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#232c38"),
                      (QPalette.ToolTipText, "#e6ebf2"), (QPalette.PlaceholderText, "#7d8898")):
        pal.setColor(role, QColor(col))
    return pal


def apply_theme(app, theme: str):
    global IS_DARK
    dark = theme == "dark"
    if theme == "system":
        try:
            dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
        except Exception:
            dark = False
    IS_DARK = dark
    app.setStyle("Fusion")
    app.setPalette(_dark_palette() if dark else app.style().standardPalette())
    app.setStyleSheet(DARK_STYLE if dark else STYLE)
    for w in app.topLevelWidgets():
        w.update()


def run():
    if sys.platform.startswith("win"):
        try:  # أيقونة صحيحة في شريط المهام
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TurboDM.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("TurboDM")
    app.setLayoutDirection(Qt.RightToLeft)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI", 10))
    settings = Settings.load()
    apply_theme(app, settings.theme)
    try:  # لو المستخدم غيّر وضع ويندوز (فاتح/داكن) والبرنامج شغال
        app.styleHints().colorSchemeChanged.connect(
            lambda *_: settings.theme == "system" and apply_theme(app, "system"))
    except Exception:
        pass
    if settings.start_with_windows:
        system.set_autostart(True)       # يحدّث المسار لو اتنقل البرنامج
    mgr = DownloadManager(settings)
    win = MainWindow(mgr)
    if not (settings.start_minimized or "--minimized" in sys.argv):
        win.show()
    # استكمال ما كان يعمل قبل الإغلاق
    QTimer.singleShot(1500, mgr._fill_slots)
    app.aboutToQuit.connect(win._shutdown)
    sys.exit(app.exec())
