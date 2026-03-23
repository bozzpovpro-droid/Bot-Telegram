# -*- coding: utf-8 -*-
# PyQt5 UI (single-file) — Video Downloader style layout with buttons + timeline
# pip install PyQt5

import importlib.util
import argparse
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PYQT_AVAILABLE = False
PYQT_IMPORT_ERROR = None
try:
    if "--telegram-bot" in sys.argv:
        raise ImportError("PyQt5 is not required in telegram bot mode")
    from PyQt5.QtCore import Qt, QRectF, QPointF, QSize, QProcess
    from PyQt5.QtGui import QFont, QColor, QPainter, QPen, QBrush
    from PyQt5.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
        QFrame, QLabel, QPushButton, QLineEdit, QToolButton, QSplitter, QGroupBox,
        QTableWidget, QTableWidgetItem, QHeaderView, QTextEdit, QListWidget,
        QCheckBox, QComboBox, QSpinBox, QFileDialog, QSlider, QAbstractItemView,
        QSizePolicy, QSpacerItem, QMessageBox
    )
    PYQT_AVAILABLE = True
except ImportError as exc:
    PYQT_IMPORT_ERROR = exc

    class _QtStub:
        Expanding = 0
        Fixed = 0
        LeftButton = 0
        transparent = None
        white = None
        NoFrame = 0
        Horizontal = 0
        Vertical = 0
        AlignCenter = 0

    class _WidgetStub:
        def __init__(self, *args, **kwargs):
            pass

    Qt = _QtStub()
    QRectF = QPointF = QSize = QProcess = _WidgetStub
    QFont = QColor = QPainter = QPen = QBrush = _WidgetStub
    QApplication = QMainWindow = QWidget = QVBoxLayout = QHBoxLayout = QGridLayout = _WidgetStub
    QFrame = QLabel = QPushButton = QLineEdit = QToolButton = QSplitter = QGroupBox = _WidgetStub
    QTableWidget = QTableWidgetItem = QHeaderView = QTextEdit = QListWidget = _WidgetStub
    QCheckBox = QComboBox = QSpinBox = QFileDialog = QSlider = QAbstractItemView = _WidgetStub
    QSizePolicy = QSpacerItem = QMessageBox = _WidgetStub

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

URL_REGEX = re.compile(r"https?://[^\s<>\"]+")
BARE_URL_REGEX = re.compile(r"(?<!@)\b(?:www\.)?[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s<>\"]*)?")


def extract_urls(text):
    urls = []
    seen = set()
    raw_text = text or ""
    candidates = URL_REGEX.findall(raw_text)
    for match in BARE_URL_REGEX.findall(raw_text):
        if not match.lower().startswith(("http://", "https://")):
            candidates.append(f"https://{match}")

    for match in candidates:
        url = match.strip().rstrip(".,!?;:)]}\"'")
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        if url in seen:
            continue
        seen.add(url)
        urls.append(url)
    return urls


COOKIE_REQUIRED_DOMAINS = ("douyin.com", "iesdouyin.com", "tiktok.com")


def _host_of(url):
    try:
        return (urllib.parse.urlparse(url).netloc or "").lower()
    except Exception:
        return ""


def should_use_browser_cookies(urls):
    for url in urls or []:
        host = _host_of(url)
        if any(domain in host for domain in COOKIE_REQUIRED_DOMAINS):
            return True
    return False


def is_windows_service_profile():
    if os.name != "nt":
        return False

    paths = [
        os.environ.get("LOCALAPPDATA", ""),
        os.environ.get("USERPROFILE", ""),
    ]
    markers = (
        "\\system32\\config\\systemprofile",
        "\\windows\\serviceprofiles\\localsystem",
        "\\windows\\serviceprofiles\\networkservice",
        "\\windows\\serviceprofiles\\localservice",
    )
    for value in paths:
        normalized = value.replace("/", "\\").lower()
        if any(marker in normalized for marker in markers):
            return True
    return False


def is_cookie_copy_error(text):
    value = (text or "").lower()
    cookie_error_signals = [
        "failed to decrypt",
        "dpapi",
        "could not copy",
        "cookie database",
        "could not find firefox cookies database",
        "extracting cookies from",
    ]
    return any(signal in value for signal in cookie_error_signals)


def get_cookie_browser_candidates(urls):
    if not should_use_browser_cookies(urls):
        return []

    # Windows scheduled tasks that run as SYSTEM/Service accounts cannot access
    # the interactive user's browser profile, so browser-cookie extraction will fail.
    if is_windows_service_profile():
        return []

    configured = os.environ.get("YTDLP_COOKIES_BROWSER")
    if configured is not None:
        raw = [part.strip() for part in configured.split(",")]
        candidates = [item for item in raw if item and item.lower() != "none"]
    elif os.name == "nt":
        candidates = ["edge", "chrome", "firefox"]
    else:
        candidates = ["chrome", "firefox", "edge"]

    seen = set()
    result = []
    for browser in candidates:
        key = browser.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(browser)
    return result


def build_cookie_args(urls, browser=None):
    if not should_use_browser_cookies(urls):
        return []

    cookie_file = (os.environ.get("YTDLP_COOKIES_FILE") or "").strip()
    if cookie_file:
        return ["--cookies", cookie_file]

    if browser is not None and str(browser).lower() == "none":
        return []

    if browser is None:
        candidates = get_cookie_browser_candidates(urls)
        if not candidates:
            return []
        browser = candidates[0]
    return ["--cookies-from-browser", browser]


class TimelineView(QFrame):
    """Lightweight timeline with ticks + playhead + In/Out markers."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(86)
        self.setMaximumHeight(120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.duration_ms = 120_000
        self.playhead_ms = 0
        self.in_ms = 0
        self.out_ms = 120_000
        self.zoom = 1.0

        self._bg = QColor("#14161a")
        self._track = QColor("#1f232a")
        self._tick_major = QColor("#6b7280")
        self._tick_minor = QColor("#3b414c")
        self._text = QColor("#cbd5e1")
        self._playhead = QColor("#22c55e")
        self._marker = QColor("#eab308")

        self.setMouseTracking(True)

    def setDurationMs(self, ms: int):
        self.duration_ms = max(1, int(ms))
        self.out_ms = min(self.out_ms, self.duration_ms)
        self.playhead_ms = min(self.playhead_ms, self.duration_ms)
        self.update()

    def setPlayheadMs(self, ms: int):
        self.playhead_ms = max(0, min(int(ms), self.duration_ms))
        self.update()

    def setInOutMs(self, in_ms: int, out_ms: int):
        in_ms = max(0, min(int(in_ms), self.duration_ms))
        out_ms = max(0, min(int(out_ms), self.duration_ms))
        if out_ms < in_ms:
            in_ms, out_ms = out_ms, in_ms
        self.in_ms, self.out_ms = in_ms, out_ms
        self.playhead_ms = max(self.in_ms, min(self.playhead_ms, self.out_ms))
        self.update()

    def setZoom(self, z: float):
        self.zoom = max(0.5, min(float(z), 5.0))
        self.update()

    def _x_from_ms(self, ms: int, rect: QRectF) -> float:
        usable_w = rect.width()
        t = ms / self.duration_ms
        return rect.left() + (t * usable_w)

    def _ms_from_x(self, x: float, rect: QRectF) -> int:
        t = (x - rect.left()) / max(1.0, rect.width())
        t = max(0.0, min(t, 1.0))
        return int(t * self.duration_ms)

    def _fmt_time(self, ms: int) -> str:
        s = ms // 1000
        hh = s // 3600
        mm = (s % 3600) // 60
        ss = s % 60
        if hh > 0:
            return f"{hh:02d}:{mm:02d}:{ss:02d}"
        return f"{mm:02d}:{ss:02d}"

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)

        p.fillRect(self.rect(), QBrush(Qt.transparent))
        p.fillRect(self.rect(), QBrush(self._bg))

        pad = 10
        top = 12
        track_h = 40
        r = QRectF(pad, top, self.width() - pad * 2, track_h)

        # track
        p.fillRect(r, QBrush(self._track))

        # ticks
        # Determine major tick spacing based on zoom + width
        # aim ~10-14 major ticks
        seconds = max(1, self.duration_ms // 1000)
        approx_major = max(1, int(seconds / max(10, min(14, self.width() // 90))))
        # normalize to nice steps
        nice_steps = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600]
        major_step = min(nice_steps, key=lambda v: abs(v - approx_major))
        minor_step = max(1, major_step // 5)

        p.setFont(QFont("Segoe UI", 8))
        for s in range(0, seconds + 1):
            ms = s * 1000
            x = self._x_from_ms(ms, r)
            if s % major_step == 0:
                p.setPen(QPen(self._tick_major, 1))
                p.drawLine(int(x), int(r.top()), int(x), int(r.bottom()))
                label = self._fmt_time(ms)
                p.setPen(QPen(self._text, 1))
                p.drawText(int(x) + 4, int(r.bottom()) + 18, label)
            elif s % minor_step == 0:
                p.setPen(QPen(self._tick_minor, 1))
                p.drawLine(int(x), int(r.top() + 18), int(x), int(r.bottom()))

        # in/out region highlight
        xin = self._x_from_ms(self.in_ms, r)
        xout = self._x_from_ms(self.out_ms, r)
        sel = QRectF(min(xin, xout), r.top(), abs(xout - xin), r.height())
        p.fillRect(sel, QBrush(Qt.white))
        p.setOpacity(0.08)
        p.fillRect(sel, QBrush(Qt.white))
        p.setOpacity(1.0)

        # in/out markers
        p.setPen(QPen(self._marker, 2))
        p.drawLine(int(xin), int(r.top()), int(xin), int(r.bottom()))
        p.drawLine(int(xout), int(r.top()), int(xout), int(r.bottom()))

        # playhead
        xph = self._x_from_ms(self.playhead_ms, r)
        p.setPen(QPen(self._playhead, 2))
        p.drawLine(int(xph), int(r.top() - 6), int(xph), int(r.bottom() + 6))

        # time readout
        p.setPen(QPen(self._text, 1))
        p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        p.drawText(pad, self.height() - 10, f"Playhead: {self._fmt_time(self.playhead_ms)}    "
                                           f"In: {self._fmt_time(self.in_ms)}    Out: {self._fmt_time(self.out_ms)}")

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            pad = 10
            r = QRectF(pad, 12, self.width() - pad * 2, 40)
            if r.contains(QPointF(ev.pos())):
                ms = self._ms_from_x(ev.pos().x(), r)
                self.setPlayheadMs(ms)

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.LeftButton:
            pad = 10
            r = QRectF(pad, 12, self.width() - pad * 2, 40)
            if r.contains(QPointF(ev.pos())):
                ms = self._ms_from_x(ev.pos().x(), r)
                self.setPlayheadMs(ms)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Video Downloader — UI (Qt5)")
        self.resize(1280, 780)
        self.download_active = False
        self.download_paused = False
        self.is_muted = False
        self.is_fullscreen = False
        self.play_step_ms = 1000
        self._play_timer = None
        self._is_playing = False
        self._fetch_process = None
        self._fetch_buffer = ""
        self._download_process = None
        self._download_program = ""
        self._download_buffer = ""
        self._download_folder = ""
        self._download_common_args = []
        self._download_urls = []
        self._download_cookie_candidates = []
        self._download_cookie_index = -1
        self._download_cookie_copy_error = False
        self._download_tried_without_cookies = False
        self._download_quality_label = ""

        root = QWidget()
        self.setCentralWidget(root)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(10)

        # ---------- TOP BAR ----------
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFrameShape(QFrame.NoFrame)
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(10, 10, 10, 10)
        top_layout.setSpacing(8)

        self.btnPaste = QPushButton("Paste URL")
        self.btnFetch = QPushButton("Fetch Info")
        self.btnDownload = QPushButton("Download")
        self.btnPause = QPushButton("Pause")
        self.btnStop = QPushButton("Stop")
        self.btnClear = QPushButton("Clear")
        self.btnSettings = QPushButton("Settings")

        self.urlEdit = QTextEdit()
        self.urlEdit.setPlaceholderText("https://example.com/video1\nv.douyin.com/xxxx")
        self.urlEdit.setAcceptRichText(False)
        self.urlEdit.setFixedHeight(64)

        top_layout.addWidget(self.btnPaste)
        top_layout.addWidget(self.urlEdit, 1)
        top_layout.addWidget(self.btnFetch)
        top_layout.addSpacing(6)
        top_layout.addWidget(self.btnDownload)
        top_layout.addWidget(self.btnPause)
        top_layout.addWidget(self.btnStop)
        top_layout.addSpacing(6)
        top_layout.addWidget(self.btnClear)
        top_layout.addWidget(self.btnSettings)

        # ---------- MIDDLE SPLIT ----------
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        # LEFT: preview + queue + logs
        left = QFrame()
        left.setObjectName("LeftPanel")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        preview_box = QGroupBox("Preview")
        pv_layout = QVBoxLayout(preview_box)
        pv_layout.setContentsMargins(10, 10, 10, 10)
        pv_layout.setSpacing(8)

        self.preview = QLabel("Video Preview / Thumbnail")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(280)
        self.preview.setStyleSheet("border: 1px dashed rgba(255,255,255,0.18); border-radius: 10px;")
        pv_layout.addWidget(self.preview)

        btn_row = QHBoxLayout()
        self.btnPlay = QToolButton(); self.btnPlay.setText("▶")
        self.btnPrev = QToolButton(); self.btnPrev.setText("⏮")
        self.btnNext = QToolButton(); self.btnNext.setText("⏭")
        self.btnMute = QToolButton(); self.btnMute.setText("🔈")
        self.btnFullscreen = QToolButton(); self.btnFullscreen.setText("⛶")
        for b in (self.btnPrev, self.btnPlay, self.btnNext, self.btnMute, self.btnFullscreen):
            b.setFixedSize(QSize(42, 30))
        btn_row.addWidget(self.btnPrev)
        btn_row.addWidget(self.btnPlay)
        btn_row.addWidget(self.btnNext)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btnMute)
        btn_row.addWidget(self.btnFullscreen)
        pv_layout.addLayout(btn_row)

        queue_box = QGroupBox("Queue")
        q_layout = QVBoxLayout(queue_box)
        q_layout.setContentsMargins(10, 10, 10, 10)
        self.queueList = QListWidget()
        self.queueList.addItem("— (queue item placeholder) —")
        q_layout.addWidget(self.queueList)

        logs_box = QGroupBox("Logs")
        lg_layout = QVBoxLayout(logs_box)
        lg_layout.setContentsMargins(10, 10, 10, 10)
        self.logs = QTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setPlaceholderText("Log output…")
        lg_layout.addWidget(self.logs)

        left_layout.addWidget(preview_box, 2)
        left_layout.addWidget(queue_box, 1)
        left_layout.addWidget(logs_box, 1)

        # RIGHT: info + formats + output options
        right = QFrame()
        right.setObjectName("RightPanel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        info_box = QGroupBox("Video Info")
        info_layout = QGridLayout(info_box)
        info_layout.setContentsMargins(10, 10, 10, 10)
        info_layout.setHorizontalSpacing(10)
        info_layout.setVerticalSpacing(8)

        def mk_label(text, bold=False):
            lb = QLabel(text)
            if bold:
                f = lb.font()
                f.setBold(True)
                lb.setFont(f)
            lb.setWordWrap(True)
            return lb

        info_layout.addWidget(mk_label("Title:", True), 0, 0)
        self.lbTitle = mk_label("—")
        info_layout.addWidget(self.lbTitle, 0, 1)

        info_layout.addWidget(mk_label("Author/Page:", True), 1, 0)
        self.lbAuthor = mk_label("—")
        info_layout.addWidget(self.lbAuthor, 1, 1)

        info_layout.addWidget(mk_label("Duration:", True), 2, 0)
        self.lbDuration = mk_label("—")
        info_layout.addWidget(self.lbDuration, 2, 1)

        info_layout.addWidget(mk_label("Status:", True), 3, 0)
        self.lbStatus = mk_label("Idle")
        info_layout.addWidget(self.lbStatus, 3, 1)

        formats_box = QGroupBox("Formats / Quality")
        fm_layout = QVBoxLayout(formats_box)
        fm_layout.setContentsMargins(10, 10, 10, 10)
        fm_layout.setSpacing(8)

        self.tblFormats = QTableWidget(8, 6)
        self.tblFormats.setHorizontalHeaderLabels(["Quality", "Format", "Size", "Audio", "FPS", "Notes"])
        self.tblFormats.verticalHeader().setVisible(False)
        self.tblFormats.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tblFormats.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tblFormats.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tblFormats.setAlternatingRowColors(True)

        demo = [
            ("1080p", "MP4", "—", "AAC", "30", "Best"),
            ("720p",  "MP4", "—", "AAC", "30", ""),
            ("480p",  "MP4", "—", "AAC", "30", ""),
            ("360p",  "MP4", "—", "AAC", "30", ""),
            ("Audio", "MP3", "—", "—",  "—",  "Audio only"),
        ]
        for r, row in enumerate(demo):
            if r >= self.tblFormats.rowCount():
                break
            for c, val in enumerate(row):
                self.tblFormats.setItem(r, c, QTableWidgetItem(val))

        fm_layout.addWidget(self.tblFormats)

        opt_row = QHBoxLayout()
        self.cbContainer = QComboBox()
        self.cbContainer.addItems(["MP4", "MKV", "WEBM", "MP3"])
        self.cbSpeed = QComboBox()
        self.cbSpeed.addItems(["Normal", "Fast", "Very Fast"])
        self.ckMergeAudio = QCheckBox("Merge Audio")
        self.ckSubtitles = QCheckBox("Download Subtitles")
        opt_row.addWidget(QLabel("Container:"))
        opt_row.addWidget(self.cbContainer)
        opt_row.addSpacing(10)
        opt_row.addWidget(QLabel("Speed:"))
        opt_row.addWidget(self.cbSpeed)
        opt_row.addStretch(1)
        opt_row.addWidget(self.ckMergeAudio)
        opt_row.addWidget(self.ckSubtitles)
        fm_layout.addLayout(opt_row)

        output_box = QGroupBox("Output")
        out_layout = QGridLayout(output_box)
        out_layout.setContentsMargins(10, 10, 10, 10)
        out_layout.setHorizontalSpacing(10)
        out_layout.setVerticalSpacing(8)

        self.outPath = QLineEdit()
        self.outPath.setPlaceholderText("Choose download folder…")
        self.btnBrowse = QPushButton("Browse")
        self.ckAutoOpen = QCheckBox("Open folder when done")
        self.ckAutoName = QCheckBox("Auto rename (safe)")
        self.ckAutoName.setChecked(True)

        self.spThreads = QSpinBox()
        self.spThreads.setRange(1, 32)
        self.spThreads.setValue(8)

        out_layout.addWidget(QLabel("Folder:"), 0, 0)
        out_layout.addWidget(self.outPath, 0, 1)
        out_layout.addWidget(self.btnBrowse, 0, 2)

        out_layout.addWidget(QLabel("Threads:"), 1, 0)
        out_layout.addWidget(self.spThreads, 1, 1)
        out_layout.addItem(QSpacerItem(1, 1, QSizePolicy.Expanding, QSizePolicy.Minimum), 1, 2)

        out_layout.addWidget(self.ckAutoOpen, 2, 1)
        out_layout.addWidget(self.ckAutoName, 3, 1)

        right_layout.addWidget(info_box)
        right_layout.addWidget(formats_box, 2)
        right_layout.addWidget(output_box)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        # ---------- BOTTOM: TIMELINE / TRIM ----------
        bottom = QFrame()
        bottom.setObjectName("BottomPanel")
        bottom_layout = QVBoxLayout(bottom)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(8)

        trim_box = QGroupBox("Timeline / Trim")
        trim_layout = QVBoxLayout(trim_box)
        trim_layout.setContentsMargins(10, 10, 10, 10)
        trim_layout.setSpacing(8)

        controls = QHBoxLayout()
        self.btnMarkIn = QPushButton("Mark In")
        self.btnMarkOut = QPushButton("Mark Out")
        self.btnResetTrim = QPushButton("Reset")
        self.btnStepBack = QToolButton(); self.btnStepBack.setText("⟲")
        self.btnStepFwd = QToolButton(); self.btnStepFwd.setText("⟳")
        self.btnStepBack.setFixedSize(40, 30)
        self.btnStepFwd.setFixedSize(40, 30)

        self.zoomSlider = QSlider(Qt.Horizontal)
        self.zoomSlider.setRange(50, 500)
        self.zoomSlider.setValue(100)

        controls.addWidget(self.btnStepBack)
        controls.addWidget(self.btnStepFwd)
        controls.addSpacing(6)
        controls.addWidget(self.btnMarkIn)
        controls.addWidget(self.btnMarkOut)
        controls.addWidget(self.btnResetTrim)
        controls.addStretch(1)
        controls.addWidget(QLabel("Zoom:"))
        controls.addWidget(self.zoomSlider, 1)

        self.timeline = TimelineView()
        self.playheadSlider = QSlider(Qt.Horizontal)
        self.playheadSlider.setRange(0, 120_000)
        self.playheadSlider.setValue(0)

        trim_layout.addLayout(controls)
        trim_layout.addWidget(self.timeline)
        trim_layout.addWidget(self.playheadSlider)

        bottom_layout.addWidget(trim_box)

        # Assemble
        root_layout.addWidget(top_bar)
        root_layout.addWidget(splitter, 1)
        root_layout.addWidget(bottom)

        self.statusBar().showMessage("Ready")

        # ---------- Signals ----------
        self.btnPaste.clicked.connect(self._paste_url)
        self.btnFetch.clicked.connect(self._fetch_info)
        self.btnDownload.clicked.connect(self._start_download)
        self.btnPause.clicked.connect(self._pause_download)
        self.btnStop.clicked.connect(self._stop_download)
        self.btnClear.clicked.connect(self._clear_all)
        self.btnSettings.clicked.connect(self._show_settings)
        self.btnBrowse.clicked.connect(self._browse_folder)
        self.playheadSlider.valueChanged.connect(self._on_playhead_slider)
        self.zoomSlider.valueChanged.connect(self._on_zoom)

        self.btnMarkIn.clicked.connect(self._mark_in)
        self.btnMarkOut.clicked.connect(self._mark_out)
        self.btnResetTrim.clicked.connect(self._reset_trim)
        self.btnPlay.clicked.connect(self._toggle_playback)
        self.btnPrev.clicked.connect(self._seek_backward)
        self.btnNext.clicked.connect(self._seek_forward)
        self.btnMute.clicked.connect(self._toggle_mute)
        self.btnFullscreen.clicked.connect(self._toggle_fullscreen)
        self.btnStepBack.clicked.connect(self._seek_backward)
        self.btnStepFwd.clicked.connect(self._seek_forward)

        # ---------- Style ----------
        self._apply_style()
        self._init_runtime()

    def _apply_style(self):
        self.setStyleSheet("""
        QWidget { font-family: Segoe UI; font-size: 10pt; color: #e5e7eb; background: #0f1115; }
        QGroupBox {
            border: 1px solid rgba(255,255,255,0.10);
            border-radius: 12px;
            margin-top: 12px;
            padding: 8px;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            left: 12px;
            padding: 0 6px;
            color: #cbd5e1;
        }
        #TopBar {
            background: #14161a;
            border: 1px solid rgba(255,255,255,0.10);
            border-radius: 14px;
        }
        QLineEdit {
            background: #0b0d10;
            border: 1px solid rgba(255,255,255,0.12);
            border-radius: 10px;
            padding: 8px 10px;
        }
        QTextEdit, QListWidget, QTableWidget {
            background: #0b0d10;
            border: 1px solid rgba(255,255,255,0.10);
            border-radius: 10px;
        }
        QPushButton {
            background: #1c212a;
            border: 1px solid rgba(255,255,255,0.12);
            border-radius: 10px;
            padding: 8px 12px;
        }
        QPushButton:hover { background: #222837; }
        QPushButton:pressed { background: #161a22; }
        QToolButton {
            background: #1c212a;
            border: 1px solid rgba(255,255,255,0.12);
            border-radius: 10px;
        }
        QHeaderView::section {
            background: #14161a;
            border: none;
            padding: 8px;
            color: #cbd5e1;
        }
        QSlider::groove:horizontal {
            height: 8px; background: rgba(255,255,255,0.10); border-radius: 999px;
        }
        QSlider::handle:horizontal {
            width: 18px; margin: -6px 0; border-radius: 9px;
            background: #22c55e;
        }
        """)

    def _init_runtime(self):
        self._play_timer = self.startTimer(250)
        self._set_download_buttons()
        self._sync_preview_state()
        self._log("Application started.")

    def _resolve_ytdlp_base_command(self):
        if importlib.util.find_spec("yt_dlp") is not None:
            return sys.executable, ["-m", "yt_dlp"]
        if shutil.which("yt-dlp"):
            return "yt-dlp", []
        if shutil.which("yt-dlp.exe"):
            return "yt-dlp.exe", []
        return None, None

    def _require_ytdlp(self):
        program, base_args = self._resolve_ytdlp_base_command()
        if program is not None:
            return program, base_args

        msg = "yt-dlp is not installed. Install it with: pip install yt-dlp"
        self.lbStatus.setText("yt-dlp missing")
        self._log(msg)
        QMessageBox.warning(self, "Missing yt-dlp", msg)
        return None, None

    def _format_duration(self, seconds):
        if seconds is None:
            return "-"
        return self.timeline._fmt_time(int(seconds) * 1000)

    def _format_bytes(self, value):
        if value in (None, 0):
            return "-"

        size = float(value)
        units = ["B", "KB", "MB", "GB", "TB"]
        for unit in units:
            if size < 1024.0 or unit == units[-1]:
                if unit == "B":
                    return f"{int(size)} {unit}"
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return "-"

    def _choose_format_selector(self):
        row = self.tblFormats.currentRow()
        if row < 0:
            row = 0
            self.tblFormats.selectRow(0)

        quality_item = self.tblFormats.item(row, 0)
        format_id = quality_item.data(Qt.UserRole) if quality_item else None
        note_item = self.tblFormats.item(row, 5)
        is_audio = bool(note_item and note_item.data(Qt.UserRole))
        quality = quality_item.text() if quality_item else "Auto"

        if not format_id:
            if self.cbContainer.currentText() == "MP3":
                return "bestaudio/best", True, quality
            return "bestvideo*+bestaudio/best", False, quality

        return format_id, is_audio, quality

    def _populate_formats(self, info):
        formats = info.get("formats") or []
        rows = []
        seen = set()

        for fmt in formats:
            format_id = fmt.get("format_id")
            ext = (fmt.get("ext") or "-").upper()
            vcodec = fmt.get("vcodec") or "none"
            acodec = fmt.get("acodec") or "none"
            is_audio = vcodec == "none" and acodec != "none"
            if is_audio:
                quality = "Audio"
                fps = "-"
            else:
                quality = fmt.get("format_note") or (f"{fmt.get('height')}p" if fmt.get("height") else fmt.get("resolution")) or "Video"
                fps = str(fmt.get("fps") or "-")

            key = (quality, ext, is_audio)
            if key in seen or not format_id:
                continue
            seen.add(key)

            size = fmt.get("filesize") or fmt.get("filesize_approx")
            audio = "-" if acodec == "none" else acodec
            note = "Audio only" if is_audio else (fmt.get("format_note") or "")
            rows.append((quality, ext, self._format_bytes(size), audio, fps, note, format_id, is_audio))

        def sort_key(item):
            label = item[0]
            if label == "Audio":
                return (-1, 0)
            match = re.search(r"(\d+)", label)
            return (1, int(match.group(1)) if match else 0)

        rows.sort(key=sort_key, reverse=True)
        rows = rows[:8]

        self.tblFormats.clearContents()
        self.tblFormats.setRowCount(max(8, len(rows)))
        for r in range(self.tblFormats.rowCount()):
            for c in range(self.tblFormats.columnCount()):
                self.tblFormats.setItem(r, c, QTableWidgetItem(""))

        for r, row in enumerate(rows):
            quality, ext, size, audio, fps, note, format_id, is_audio = row
            values = [quality, ext, size, audio, fps, note]
            for c, val in enumerate(values):
                item = QTableWidgetItem(val)
                if c == 0:
                    item.setData(Qt.UserRole, format_id)
                if c == 5:
                    item.setData(Qt.UserRole, is_audio)
                self.tblFormats.setItem(r, c, item)

        if rows:
            self.tblFormats.selectRow(0)

    def _browse_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Select Folder")
        if path:
            self.outPath.setText(path)
            self._log(f"Output folder set: {path}")

    def _on_playhead_slider(self, v):
        self.timeline.setPlayheadMs(v)

    def _on_zoom(self, v):
        self.timeline.setZoom(v / 100.0)

    def _mark_in(self):
        ms = self.playheadSlider.value()
        self.timeline.setInOutMs(ms, self.timeline.out_ms)
        self._log(f"Mark In set to {self.timeline._fmt_time(ms)}")

    def _mark_out(self):
        ms = self.playheadSlider.value()
        self.timeline.setInOutMs(self.timeline.in_ms, ms)
        self._log(f"Mark Out set to {self.timeline._fmt_time(ms)}")

    def _reset_trim(self):
        self.timeline.setInOutMs(0, self.timeline.duration_ms)
        self._log("Trim reset.")

    def _paste_url(self):
        text = QApplication.clipboard().text().strip()
        if not text:
            self._log("Clipboard is empty.")
            self.statusBar().showMessage("Clipboard is empty", 3000)
            return
        urls = extract_urls(text)
        if not urls:
            self._log("Clipboard has no valid URL.")
            self.statusBar().showMessage("No valid URL in clipboard", 3000)
            return

        self.urlEdit.setPlainText("\n".join(urls))
        if len(urls) == 1:
            self._log(f"Pasted URL: {urls[0]}")
            self.statusBar().showMessage("URL pasted", 3000)
            return

        self._log(f"Pasted {len(urls)} URLs.")
        self.statusBar().showMessage(f"Pasted {len(urls)} URLs", 3000)

    def _fetch_info(self):
        urls = extract_urls(self.urlEdit.toPlainText().strip())
        if not urls:
            self.lbStatus.setText("Missing URL")
            self._log("No URL to fetch.")
            self.statusBar().showMessage("Enter a URL first", 3000)
            return
        url = urls[0]
        if len(urls) > 1:
            self._log(f"Found {len(urls)} URLs. Fetching metadata for the first one only.")

        program, base_args = self._require_ytdlp()
        if not program:
            return

        if self._fetch_process and self._fetch_process.state() != QProcess.NotRunning:
            self._fetch_process.kill()

        self._fetch_buffer = ""
        self._fetch_process = QProcess(self)
        self._fetch_process.setProcessChannelMode(QProcess.MergedChannels)
        self._fetch_process.readyReadStandardOutput.connect(self._on_fetch_output)
        self._fetch_process.finished.connect(self._on_fetch_finished)

        args = base_args + [
            "--dump-single-json",
            "--no-warnings",
            "--no-playlist",
        ]
        cookie_args = build_cookie_args([url])
        if cookie_args:
            args.extend(cookie_args)
            if cookie_args[0] == "--cookies-from-browser":
                self._log(f"Using browser cookies for this domain: {cookie_args[-1]}")
            else:
                self._log(f"Using cookie file: {cookie_args[-1]}")
        args.append(url)
        self._fetch_process.start(program, args)
        self.lbStatus.setText("Fetching info...")
        self.statusBar().showMessage("Fetching video info...", 3000)
        self._log(f"Fetching metadata for: {url}")

    def _on_fetch_output(self):
        if not self._fetch_process:
            return
        chunk = bytes(self._fetch_process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._fetch_buffer += chunk

    def _on_fetch_finished(self, exit_code, exit_status):
        raw = self._fetch_buffer.strip()
        self._fetch_process = None
        if exit_code != 0:
            self.lbStatus.setText("Fetch failed")
            self._log(raw or "Failed to fetch metadata.")
            self.statusBar().showMessage("Fetch failed", 3000)
            return

        json_line = None
        for line in reversed(raw.splitlines()):
            text = line.strip()
            if text.startswith("{") and text.endswith("}"):
                json_line = text
                break

        if not json_line:
            self.lbStatus.setText("Fetch failed")
            self._log("yt-dlp returned no JSON metadata.")
            return

        try:
            info = json.loads(json_line)
        except json.JSONDecodeError:
            self.lbStatus.setText("Fetch failed")
            self._log("Could not parse metadata JSON.")
            return

        title = info.get("title") or "Video"
        author = info.get("uploader") or info.get("channel") or info.get("extractor_key") or "-"
        duration_seconds = info.get("duration")
        duration_ms = int(duration_seconds * 1000) if duration_seconds else self.timeline.duration_ms

        self.lbTitle.setText(title)
        self.lbAuthor.setText(author)
        self.lbDuration.setText(self._format_duration(duration_seconds))
        self.lbStatus.setText("Info loaded")
        self.preview.setText(f"Preview Ready\n{title}")
        self.timeline.setDurationMs(duration_ms)
        self.timeline.setInOutMs(0, duration_ms)
        self.playheadSlider.setRange(0, duration_ms)
        self.playheadSlider.setValue(0)
        self.queueList.addItem(f"Queued: {title}")
        self._populate_formats(info)
        self._log(f"Metadata loaded: {title}")
        self.statusBar().showMessage("Video info loaded", 3000)

    def _start_download(self):
        urls = extract_urls(self.urlEdit.toPlainText().strip())
        if not urls:
            self.lbStatus.setText("Missing URL")
            self._log("Download blocked: missing URL.")
            self.statusBar().showMessage("Enter a URL first", 3000)
            return

        if self.download_active:
            self._log("A download is already running.")
            self.statusBar().showMessage("A download is already running", 3000)
            return

        folder = self.outPath.text().strip()
        if not folder:
            folder = get_default_download_dir()
            self.outPath.setText(folder)

        if not os.path.isdir(folder):
            self.lbStatus.setText("Invalid folder")
            self._log(f"Invalid output folder: {folder}")
            self.statusBar().showMessage("Choose a valid output folder", 3000)
            return

        program, base_args = self._require_ytdlp()
        if not program:
            return

        selector, is_audio, quality = self._choose_format_selector()
        container = self.cbContainer.currentText().lower()
        args = base_args + [
            "--newline",
            "--progress",
            "--no-warnings",
            "--no-playlist",
            "--paths",
            folder,
            "-o",
            "%(title)s.%(ext)s",
            "-N",
            str(self.spThreads.value()),
            "-f",
            selector,
        ]

        if is_audio or container == "mp3":
            args.extend(["-x", "--audio-format", "mp3"])
        elif container in {"mp4", "mkv", "webm"}:
            args.extend(["--merge-output-format", container])

        if self.ckSubtitles.isChecked():
            args.extend(["--write-auto-subs", "--sub-langs", "all"])

        self._download_folder = folder
        self._download_program = program
        self._download_common_args = args
        self._download_urls = list(urls)
        self._download_cookie_candidates = get_cookie_browser_candidates(urls)
        cookie_file = (os.environ.get("YTDLP_COOKIES_FILE") or "").strip()
        if self._download_cookie_candidates and not cookie_file:
            self._download_cookie_candidates.append("none")
        self._download_cookie_index = 0 if self._download_cookie_candidates else -1
        self._download_tried_without_cookies = False
        self._download_quality_label = quality
        if not self._launch_download_process():
            return
        self.download_active = True
        self.download_paused = False
        self.lbStatus.setText(f"Downloading {len(urls)} URL(s) ({quality})")
        self.btnPause.setText("Pause")
        self._set_download_buttons()
        self._log(
            f"Download started: {len(urls)} URL(s), {quality}, output={folder}, threads={self.spThreads.value()}"
        )
        self.statusBar().showMessage(f"Downloading {len(urls)} URL(s) to {folder}", 3000)

    def _launch_download_process(self):
        if self._download_process and self._download_process.state() != QProcess.NotRunning:
            self._download_process.kill()

        args = list(self._download_common_args)
        browser = None
        if self._download_cookie_index >= 0 and self._download_cookie_index < len(self._download_cookie_candidates):
            browser = self._download_cookie_candidates[self._download_cookie_index]
        cookie_args = build_cookie_args(self._download_urls, browser=browser)
        if cookie_args:
            args.extend(cookie_args)
            if cookie_args[0] == "--cookies-from-browser":
                self._log(f"Using browser cookies for this domain: {cookie_args[-1]}")
            else:
                self._log(f"Using cookie file: {cookie_args[-1]}")
        elif browser == "none":
            self._log("Retrying without browser cookies.")
        args.extend(self._download_urls)

        self._download_buffer = ""
        self._download_cookie_copy_error = False
        self._download_process = QProcess(self)
        self._download_process.setProcessChannelMode(QProcess.MergedChannels)
        self._download_process.readyReadStandardOutput.connect(self._on_download_output)
        self._download_process.finished.connect(self._on_download_finished)
        self._download_process.start(self._download_program, args)
        return True

    def _pause_download(self):
        if not self.download_active:
            self._log("Pause ignored: no active download.")
            self.statusBar().showMessage("No active download", 3000)
            return

        self._log("Pause/resume is not supported for active yt-dlp downloads in this UI.")
        self.statusBar().showMessage("Pause is not supported. Use Stop to cancel.", 4000)

    def _stop_download(self):
        if not self.download_active:
            self._log("Stop ignored: no active download.")
            self.statusBar().showMessage("No active download", 3000)
            return

        if self._download_process and self._download_process.state() != QProcess.NotRunning:
            self._download_process.kill()
        else:
            self.download_active = False
            self.download_paused = False
            self.lbStatus.setText("Stopped")
            self.btnPause.setText("Pause")
            self._set_download_buttons()
            self._log("Download stopped.")
            self.statusBar().showMessage("Download stopped", 3000)

    def _on_download_output(self):
        if not self._download_process:
            return

        chunk = bytes(self._download_process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._download_buffer += chunk

        lines = self._download_buffer.splitlines(keepends=True)
        if lines and not lines[-1].endswith(("\n", "\r")):
            self._download_buffer = lines.pop()
        else:
            self._download_buffer = ""

        for line in lines:
            self._handle_download_line(line.strip())

    def _handle_download_line(self, line):
        if not line:
            return

        self._log(line)
        if is_cookie_copy_error(line):
            self._download_cookie_copy_error = True

        if "[download]" in line:
            match = re.search(r"(\d+(?:\.\d+)?)%", line)
            if match:
                percent = match.group(1)
                self.lbStatus.setText(f"Downloading {percent}%")
                self.statusBar().showMessage(f"Downloading {percent}%", 2000)
                return

        if line.startswith("[ExtractAudio]"):
            self.lbStatus.setText("Converting audio...")
            self.statusBar().showMessage("Converting audio...", 2000)
        elif line.startswith("[Merger]"):
            self.lbStatus.setText("Merging streams...")
            self.statusBar().showMessage("Merging streams...", 2000)

    def _on_download_finished(self, exit_code, exit_status):
        if self._download_buffer.strip():
            self._handle_download_line(self._download_buffer.strip())
            self._download_buffer = ""

        cancelled = exit_code != 0
        self._download_process = None
        has_cookie_retry = (
            cancelled
            and self._download_cookie_copy_error
            and self._download_cookie_candidates
            and self._download_cookie_index >= 0
            and self._download_cookie_index + 1 < len(self._download_cookie_candidates)
        )
        if has_cookie_retry:
            self._download_cookie_index += 1
            next_browser = self._download_cookie_candidates[self._download_cookie_index]
            if next_browser == "none":
                self._download_tried_without_cookies = True
                self._log("Cookie decryption failed. Retrying without browser cookies.")
                self.lbStatus.setText("Retrying without cookies...")
                self.statusBar().showMessage("Retrying without cookies...", 3000)
            else:
                self._log(f"Retrying download with browser cookies: {next_browser}")
                self.lbStatus.setText(f"Retrying with {next_browser} cookies...")
                self.statusBar().showMessage(f"Retrying with {next_browser} cookies...", 3000)
            self._launch_download_process()
            return

        self.download_active = False
        self.download_paused = False
        self.btnPause.setText("Pause")
        self._set_download_buttons()

        if cancelled:
            if self._download_cookie_copy_error and self._download_tried_without_cookies:
                self.lbStatus.setText("Cookie access failed")
                self._log("All browser-cookie attempts failed. Tip: set YTDLP_COOKIES_FILE=cookies.txt")
            else:
                self.lbStatus.setText("Download stopped")
            self._log("Download terminated before completion.")
            self.statusBar().showMessage("Download stopped", 3000)
            return

        self.lbStatus.setText("Completed")
        self._log("Download completed successfully.")
        self.statusBar().showMessage("Download completed", 3000)

        if self.ckAutoOpen.isChecked() and self._download_folder and hasattr(os, "startfile"):
            try:
                os.startfile(self._download_folder)
            except OSError:
                self._log(f"Could not open folder: {self._download_folder}")

    def _clear_all(self):
        if self._fetch_process and self._fetch_process.state() != QProcess.NotRunning:
            self._fetch_process.kill()
        if self._download_process and self._download_process.state() != QProcess.NotRunning:
            self._download_process.kill()
        self.urlEdit.clear()
        self.outPath.clear()
        self.lbTitle.setText("-")
        self.lbAuthor.setText("-")
        self.lbDuration.setText("-")
        self.lbStatus.setText("Idle")
        self.preview.setText("Video Preview / Thumbnail")
        self.queueList.clear()
        self.logs.clear()
        self.playheadSlider.setValue(0)
        self.timeline.setInOutMs(0, self.timeline.duration_ms)
        self.download_active = False
        self.download_paused = False
        self._is_playing = False
        self._fetch_buffer = ""
        self._download_buffer = ""
        self._fetch_process = None
        self._download_process = None
        self._download_program = ""
        self._download_common_args = []
        self._download_urls = []
        self._download_cookie_candidates = []
        self._download_cookie_index = -1
        self._download_cookie_copy_error = False
        self._download_tried_without_cookies = False
        self._download_quality_label = ""
        self.btnPause.setText("Pause")
        self._set_download_buttons()
        self._sync_preview_state()
        self.statusBar().showMessage("Cleared", 3000)

    def _show_settings(self):
        summary = (
            f"Container: {self.cbContainer.currentText()}\n"
            f"Speed: {self.cbSpeed.currentText()}\n"
            f"Threads: {self.spThreads.value()}\n"
            f"Merge audio: {'On' if self.ckMergeAudio.isChecked() else 'Off'}\n"
            f"Subtitles: {'On' if self.ckSubtitles.isChecked() else 'Off'}\n"
            f"Open folder: {'On' if self.ckAutoOpen.isChecked() else 'Off'}\n"
            f"Auto rename: {'On' if self.ckAutoName.isChecked() else 'Off'}"
        )
        QMessageBox.information(self, "Current Settings", summary)

    def _toggle_playback(self):
        self._is_playing = not self._is_playing
        self._sync_preview_state()
        self._log("Playback resumed." if self._is_playing else "Playback paused.")

    def _seek_backward(self):
        self.playheadSlider.setValue(max(0, self.playheadSlider.value() - self.play_step_ms))

    def _seek_forward(self):
        self.playheadSlider.setValue(min(self.playheadSlider.maximum(), self.playheadSlider.value() + self.play_step_ms))

    def _toggle_mute(self):
        self.is_muted = not self.is_muted
        self.btnMute.setText("MUTE OFF" if self.is_muted else "MUTE")
        self.statusBar().showMessage("Muted" if self.is_muted else "Unmuted", 3000)

    def _toggle_fullscreen(self):
        self.is_fullscreen = not self.is_fullscreen
        if self.is_fullscreen:
            self.showFullScreen()
        else:
            self.showNormal()
        self.statusBar().showMessage("Fullscreen on" if self.is_fullscreen else "Fullscreen off", 3000)

    def _set_download_buttons(self):
        self.btnDownload.setEnabled(not self.download_active)
        self.btnPause.setEnabled(self.download_active)
        self.btnStop.setEnabled(self.download_active)

    def _sync_preview_state(self):
        self.btnPlay.setText("PAUSE" if self._is_playing else "PLAY")

    def _log(self, message):
        self.logs.append(message)

    def timerEvent(self, event):
        if self._play_timer is None or event.timerId() != self._play_timer:
            return super().timerEvent(event)

        if not self._is_playing:
            return

        next_value = self.playheadSlider.value() + 250
        if next_value >= self.playheadSlider.maximum():
            next_value = self.playheadSlider.maximum()
            self._is_playing = False
            self._sync_preview_state()
        self.playheadSlider.setValue(next_value)


def resolve_ytdlp_base_command():
    if importlib.util.find_spec("yt_dlp") is not None:
        return [sys.executable, "-m", "yt_dlp"]
    exe = shutil.which("yt-dlp") or shutil.which("yt-dlp.exe")
    if exe:
        return [exe]
    return None


def get_process_error_text(result):
    parts = []
    for value in (result.stdout, result.stderr):
        text = (value or "").strip()
        if text:
            parts.append(text)
    return "\n".join(parts).strip() or "yt-dlp failed"


def run_ytdlp_json(url):
    base_cmd = resolve_ytdlp_base_command()
    if not base_cmd:
        raise RuntimeError("yt-dlp is not installed. Run: pip install yt-dlp")

    cookie_file = (os.environ.get("YTDLP_COOKIES_FILE") or "").strip()
    cookie_candidates = get_cookie_browser_candidates([url]) if not cookie_file else []
    if cookie_candidates and not cookie_file:
        cookie_candidates.append("none")
    if not cookie_candidates:
        cookie_candidates = [None]

    last_error = None
    for browser in cookie_candidates:
        cmd = base_cmd + ["--dump-single-json", "--no-warnings", "--no-playlist"]
        cmd.extend(build_cookie_args([url], browser=browser))
        cmd.append(url)
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            error_text = get_process_error_text(result)
            last_error = error_text
            if browser and browser != "none" and is_cookie_copy_error(error_text):
                continue
            raise RuntimeError(error_text)

        raw = result.stdout.strip()
        for line in reversed(raw.splitlines()):
            text = line.strip()
            if text.startswith("{") and text.endswith("}"):
                return json.loads(text)
        last_error = "yt-dlp returned no JSON metadata."

    raise RuntimeError(last_error or "yt-dlp failed")


def download_with_ytdlp(url, output_dir, format_selector="bestvideo*+bestaudio/best"):
    base_cmd = resolve_ytdlp_base_command()
    if not base_cmd:
        raise RuntimeError("yt-dlp is not installed. Run: pip install yt-dlp")

    os.makedirs(output_dir, exist_ok=True)
    cookie_file = (os.environ.get("YTDLP_COOKIES_FILE") or "").strip()
    cookie_candidates = get_cookie_browser_candidates([url]) if not cookie_file else []
    if cookie_candidates and not cookie_file:
        cookie_candidates.append("none")
    if not cookie_candidates:
        cookie_candidates = [None]

    last_result = None
    for browser in cookie_candidates:
        cmd = base_cmd + [
            "--newline",
            "--progress",
            "--no-warnings",
            "--no-playlist",
            "--paths",
            output_dir,
            "-o",
            "%(title)s.%(ext)s",
            "-f",
            format_selector,
        ]
        cmd.extend(build_cookie_args([url], browser=browser))
        cmd.append(url)
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        last_result = result
        if result.returncode == 0:
            return result
        error_text = get_process_error_text(result)
        if browser and browser != "none" and is_cookie_copy_error(error_text):
            continue
        return result

    return last_result


def find_downloaded_file(folder):
    root = Path(folder)
    if not root.exists():
        return None

    files = [p for p in root.rglob("*") if p.is_file()]
    if not files:
        return None

    files.sort(key=lambda p: (p.stat().st_mtime, p.stat().st_size), reverse=True)
    return str(files[0])


def _read_token_from_file(path):
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in raw.splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        return value
    return ""


def _is_valid_telegram_token(token):
    if not token:
        return False
    return bool(re.match(r"^\d+:[A-Za-z0-9_-]{20,}$", token.strip()))


def _get_telegram_upload_limit_bytes():
    raw = (os.environ.get("TELEGRAM_MAX_UPLOAD_MB") or "").strip()
    try:
        mb = float(raw) if raw else 49.0
    except ValueError:
        mb = 49.0
    mb = max(1.0, mb)
    return int(mb * 1024 * 1024)


def _format_size_hint(fmt):
    for key in ("filesize", "filesize_approx"):
        value = fmt.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return int(value)
    return None


def choose_telegram_format_selector(info, max_upload_bytes=None):
    max_upload_bytes = max_upload_bytes or _get_telegram_upload_limit_bytes()
    formats = info.get("formats") or []
    if not formats:
        return "best[height<=480]/best"

    ext_priority = {"mp4": 4, "m4v": 3, "mov": 2, "webm": 1}
    audio_candidates = []
    progressive_candidates = []
    adaptive_video_candidates = []

    for fmt in formats:
        format_id = fmt.get("format_id")
        if not format_id:
            continue
        size = _format_size_hint(fmt)
        ext = (fmt.get("ext") or "").lower()
        width = fmt.get("width") or 0
        height = fmt.get("height") or 0
        tbr = fmt.get("tbr") or 0
        vcodec = (fmt.get("vcodec") or "").lower()
        acodec = (fmt.get("acodec") or "").lower()
        score = (height, width, tbr, ext_priority.get(ext, 0))

        has_video = vcodec not in {"", "none"}
        has_audio = acodec not in {"", "none"}

        if has_video and has_audio and size and size <= max_upload_bytes:
            progressive_candidates.append((score, format_id))
        elif has_video and not has_audio and size:
            adaptive_video_candidates.append((score, size, format_id))
        elif has_audio and not has_video and size:
            audio_candidates.append((tbr, size, format_id))

    if progressive_candidates:
        return max(progressive_candidates)[1]

    audio_candidates.sort(reverse=True)
    best_combo = None
    for score, video_size, video_id in adaptive_video_candidates:
        for _, audio_size, audio_id in audio_candidates:
            if video_size + audio_size > max_upload_bytes:
                continue
            combo_score = (*score, video_size + audio_size)
            if best_combo is None or combo_score > best_combo[0]:
                best_combo = (combo_score, f"{video_id}+{audio_id}")
            break

    if best_combo:
        return best_combo[1]

    if max_upload_bytes <= 35 * 1024 * 1024:
        return "best[height<=360][ext=mp4]/best[height<=360]/best"
    return "best[height<=480][ext=mp4]/best[height<=480]/best"


def get_default_download_dir():
    user_home = (
        os.environ.get("USERPROFILE")
        or os.environ.get("HOME")
        or str(Path.home())
    )
    return os.path.join(user_home, "Downloads")


class TelegramDownloadBot:
    def __init__(self, token, download_dir=None, allowed_chat_ids=None, allowed_user_ids=None):
        self.token = token
        self.download_dir = download_dir or get_default_download_dir()
        self.base_url = f"https://api.telegram.org/bot{token}"
        self.offset = 0
        self.allowed_chat_ids = set(allowed_chat_ids or [])
        self.allowed_user_ids = set(allowed_user_ids or [])

    def _api_call(self, method, data=None, timeout=60):
        payload_data = dict(data or {})
        reply_markup = payload_data.get("reply_markup")
        if isinstance(reply_markup, (dict, list)):
            payload_data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        payload = urllib.parse.urlencode(payload_data).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/{method}",
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _send_message(self, chat_id, text, parse_mode=None, reply_markup=None):
        payload = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": "true",
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        self._api_call("sendMessage", payload, timeout=30)

    def _main_keyboard(self):
        return {
            "keyboard": [
                [{"text": "🟦 ជំនួយ"}],
                [{"text": "🟩 ព័ត៌មានវីដេអូ"}, {"text": "🟥 ទាញយកវីដេអូ"}],
            ],
            "resize_keyboard": True,
            "one_time_keyboard": False,
            "selective": True,
        }

    def _send_welcome(self, chat_id):
        text = (
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>🎬 Both ទាញយកវីដេអូ</b>\n"
            "✨ <b>ស្អាត  លឿន  ងាយប្រើ</b>\n"
            "━━━━━━━━━━━━━━━━━━\n\n"
            "អាចផ្ញើ URL ដោយផ្ទាល់ (១ ឬច្រើន) បានផងដែរ\n\n"
            "<b>💡 Tip:</b> ចុចប៊ូតុងខាងក្រោម ដើម្បីប្រើបានលឿន"
        )
        self._send_message(chat_id, text, parse_mode="HTML", reply_markup=self._main_keyboard())

    def _send_help(self, chat_id):
        text = (
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>📘 ជំនួយ</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "🟩 <code>/info &lt;url&gt;</code>\n"
            "បង្ហាញ ចំណងជើង / អ្នកបង្ហោះ / រយៈពេល\n\n"
            "🟥 <code>/download &lt;url1&gt; &lt;url2&gt; ...</code>\n"
            "ទាញយកវីដេអូ រួចផ្ញើឯកសារត្រឡប់\n\n"
            "🔹 ផ្ញើ URL ផ្ទាល់ ក៏ធ្វើការ download ដែរ"
        )
        self._send_message(chat_id, text, parse_mode="HTML", reply_markup=self._main_keyboard())

    def _send_unknown(self, chat_id):
        text = (
            "⚠️ ពាក្យបញ្ជាមិនត្រឹមត្រូវ\n"
            "សូមប្រើ <code>/help</code> ឬផ្ញើ URL វីដេអូដែលត្រឹមត្រូវ។"
        )
        self._send_message(chat_id, text, parse_mode="HTML", reply_markup=self._main_keyboard())

    def _send_file(self, chat_id, file_path, caption=None):
        path = Path(file_path)
        if not path.exists():
            raise RuntimeError(f"Downloaded file not found: {file_path}")
        file_size = path.stat().st_size
        max_upload_bytes = _get_telegram_upload_limit_bytes()
        if file_size > max_upload_bytes:
            file_mb = file_size / (1024 * 1024)
            max_mb = max_upload_bytes / (1024 * 1024)
            raise RuntimeError(
                f"File too large for Telegram bot upload: {file_mb:.1f}MB > {max_mb:.1f}MB. "
                "Lower video quality/format or increase TELEGRAM_MAX_UPLOAD_MB if your bot API supports larger uploads."
            )

        ext = path.suffix.lower()
        if ext in {".mp4", ".mov", ".mkv", ".webm"}:
            method = "sendVideo"
            file_field = "video"
        elif ext in {".mp3", ".m4a", ".aac", ".wav", ".ogg"}:
            method = "sendAudio"
            file_field = "audio"
        else:
            method = "sendDocument"
            file_field = "document"

        boundary = f"----CodexBoundary{int(time.time() * 1000)}"
        content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        parts = []

        def add_text(name, value):
            parts.append(f"--{boundary}\r\n".encode("utf-8"))
            parts.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
            parts.append(str(value).encode("utf-8"))
            parts.append(b"\r\n")

        add_text("chat_id", chat_id)
        if caption:
            add_text("caption", caption)

        parts.append(f"--{boundary}\r\n".encode("utf-8"))
        parts.append(
            (
                f'Content-Disposition: form-data; name="{file_field}"; '
                f'filename="{path.name}"\r\n'
            ).encode("utf-8")
        )
        parts.append(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
        parts.append(path.read_bytes())
        parts.append(b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))

        req = urllib.request.Request(
            f"{self.base_url}/{method}",
            data=b"".join(parts),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 413:
                raise RuntimeError(
                    "Telegram rejected the upload (HTTP 413: Request Entity Too Large). "
                    "Send a smaller file or lower quality."
                ) from exc
            raise

    def _extract_text(self, update):
        msg = update.get("message") or {}
        return (msg.get("text") or "").strip()

    def _extract_chat_id(self, update):
        msg = update.get("message") or {}
        chat = msg.get("chat") or {}
        return chat.get("id")

    def _extract_user_id(self, update):
        msg = update.get("message") or {}
        sender = msg.get("from") or {}
        return sender.get("id")

    def _extract_sender(self, update):
        msg = update.get("message") or {}
        return msg.get("from") or {}

    def _is_bot_sender(self, update):
        msg = update.get("message") or {}
        sender = msg.get("from") or {}
        return bool(sender.get("is_bot"))

    def _safe_folder_name(self, text):
        value = (text or "").strip()
        value = re.sub(r"[\\/:*?\"<>|]+", "_", value)
        value = re.sub(r"\s+", "_", value)
        return value[:80].strip("._") or "user_unknown"

    def _resolve_user_download_dir(self, chat_id, user_id, update):
        sender = self._extract_sender(update)
        username = sender.get("username")
        first_name = (sender.get("first_name") or "").strip()
        last_name = (sender.get("last_name") or "").strip()
        display_name = f"{first_name} {last_name}".strip()

        if username:
            label = f"user_{username}"
        elif user_id:
            label = f"user_{user_id}"
        elif chat_id:
            label = f"chat_{chat_id}"
        elif display_name:
            label = f"user_{display_name}"
        else:
            label = "user_unknown"

        user_folder = os.path.join(self.download_dir, self._safe_folder_name(label))
        os.makedirs(user_folder, exist_ok=True)
        return user_folder

    def _is_allowed(self, chat_id, user_id):
        if self.allowed_chat_ids and chat_id not in self.allowed_chat_ids:
            return False
        if self.allowed_user_ids and user_id not in self.allowed_user_ids:
            return False
        return True

    def _parse_command(self, text):
        if not text:
            return None, None
        normalized_text = text.strip()
        if normalized_text.startswith(("🟦", "🟩", "🟥")):
            normalized_text = normalized_text[1:].strip()

        if text.startswith("/start"):
            return "start", None
        if normalized_text in {"ជំនួយ", "help"}:
            return "help", None
        if normalized_text in {"ព័ត៌មានវីដេអូ", "info"}:
            return "info", ""
        if normalized_text in {"ទាញយកវីដេអូ", "download"}:
            return "download", []
        if text.startswith("/help"):
            return "help", None
        if text == "/info":
            return "info", ""
        if text.startswith("/info "):
            value = text.split(" ", 1)[1].strip()
            urls = extract_urls(value)
            if urls:
                return "info", urls[0]
            return "info", value
        if text == "/download":
            return "download", []
        if text.startswith("/download "):
            value = text.split(" ", 1)[1].strip()
            return "download", extract_urls(value)

        urls = extract_urls(text)
        if urls:
            return "download", urls
        return None, None

    def _handle_info(self, chat_id, url):
        if not url:
            self._send_message(chat_id, "របៀបប្រើ: /info <url>")
            return

        self._send_message(chat_id, "កំពុងទាញព័ត៌មានវីដេអូ...")
        try:
            info = run_ytdlp_json(url)
        except Exception as exc:
            self._send_message(chat_id, f"ទាញព័ត៌មានបរាជ័យ:\n{exc}")
            return

        title = info.get("title") or "មិនស្គាល់"
        uploader = info.get("uploader") or info.get("channel") or "-"
        duration = info.get("duration")
        duration_text = f"{int(duration) // 60:02d}:{int(duration) % 60:02d}" if duration else "-"
        self._send_message(
            chat_id,
            f"ចំណងជើង: {title}\nអ្នកបង្ហោះ: {uploader}\nរយៈពេល: {duration_text}\nURL: {url}",
        )

    def _handle_download(self, chat_id, urls, user_id=None, update=None):
        if isinstance(urls, str):
            urls = extract_urls(urls)
        urls = urls or []

        if not urls:
            self._send_message(chat_id, "របៀបប្រើ: /download <url>")
            return

        user_download_dir = self._resolve_user_download_dir(chat_id, user_id, update or {})
        max_upload_bytes = _get_telegram_upload_limit_bytes()
        self._send_message(chat_id, f"បានទទួល {len(urls)} តំណ។ កំពុងចាប់ផ្តើមទាញយក...")
        for index, url in enumerate(urls, start=1):
            self._send_message(chat_id, f"[{index}/{len(urls)}] កំពុងទាញព័ត៌មានមេតា...")
            try:
                info = run_ytdlp_json(url)
            except Exception as exc:
                self._send_message(chat_id, f"[{index}/{len(urls)}] ទាញព័ត៌មានមេតាបរាជ័យ៖\n{exc}")
                continue

            title = info.get("title") or "មិនស្គាល់"
            self._send_message(chat_id, f"[{index}/{len(urls)}] ចាប់ផ្តើមទាញយក៖\n{title}")
            target_dir = os.path.join(user_download_dir, f"tg_{int(time.time())}_{index}")
            format_selector = choose_telegram_format_selector(info, max_upload_bytes=max_upload_bytes)
            result = download_with_ytdlp(url, target_dir, format_selector=format_selector)
            if result.returncode != 0:
                error_text = (result.stdout or result.stderr or "yt-dlp failed").strip()
                self._send_message(chat_id, f"[{index}/{len(urls)}] ទាញយកបរាជ័យ៖\n{error_text[:3500]}")
                continue

            file_path = find_downloaded_file(target_dir)
            if not file_path:
                self._send_message(
                    chat_id,
                    f"[{index}/{len(urls)}] ទាញយករួចរាល់ ប៉ុន្តែមិនឃើញឯកសារ។\nបានរក្សាទុកនៅ៖ {target_dir}",
                )
                continue

            self._send_message(chat_id, f"[{index}/{len(urls)}] ទាញយករួចរាល់៖\n{title}\nកំពុងផ្ញើឯកសារ...")
            try:
                self._send_file(chat_id, file_path, caption=title[:1024])
            except Exception as exc:
                self._send_message(
                    chat_id,
                    f"[{index}/{len(urls)}] ផ្ញើឯកសារបរាជ័យ ប៉ុន្តែឯកសារបានទាញយករួច។\nទីតាំង: {file_path}\nកំហុស: {exc}",
                )

    def _handle_update(self, update):
        chat_id = self._extract_chat_id(update)
        user_id = self._extract_user_id(update)
        text = self._extract_text(update)
        if not chat_id:
            return
        if self._is_bot_sender(update):
            return
        if not text:
            return
        if not self._is_allowed(chat_id, user_id):
            self._send_message(chat_id, "មិនមានសិទ្ធិប្រើប្រាស់។")
            return

        command, value = self._parse_command(text)
        if command == "start":
            self._send_welcome(chat_id)
            return
        if command == "help":
            self._send_help(chat_id)
            return
        if command == "info":
            self._handle_info(chat_id, value)
            return
        if command == "download":
            self._handle_download(chat_id, value, user_id=user_id, update=update)
            return

        self._send_unknown(chat_id)

    def run(self):
        if self.offset == 0:
            try:
                bootstrap = self._api_call("getUpdates", {"timeout": 0, "limit": 1}, timeout=10)
                recent = bootstrap.get("result") or []
                if recent:
                    self.offset = recent[-1]["update_id"] + 1
            except Exception:
                pass
        print("Telegram bot កំពុងដំណើរការ។ ចុច Ctrl+C ដើម្បីបញ្ឈប់។")
        while True:
            try:
                response = self._api_call(
                    "getUpdates",
                    {"offset": self.offset, "timeout": 30},
                    timeout=35,
                )
                for update in response.get("result", []):
                    self.offset = update["update_id"] + 1
                    self._handle_update(update)
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                print(f"កំហុស Telegram bot: {exc}")
                time.sleep(3)


def main():
    def parse_id_list(raw):
        if not raw:
            return []
        values = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            values.append(int(part))
        return values

    parser = argparse.ArgumentParser()
    parser.add_argument("--telegram-bot", action="store_true", help="Run in Telegram bot mode")
    parser.add_argument("--token", help="Telegram bot token")
    parser.add_argument("--token-file", help="Path to a local token file (default: .secrets/telegram_bot_token.txt)")
    parser.add_argument("--download-dir", help="Folder used by Telegram bot downloads")
    parser.add_argument("--allowed-chat-ids", help="Comma-separated Telegram chat IDs allowed to use the bot")
    parser.add_argument("--allowed-user-ids", help="Comma-separated Telegram user IDs allowed to use the bot")
    args = parser.parse_args()

    if args.telegram_bot:
        default_token_file = Path(__file__).resolve().parent / ".secrets" / "telegram_bot_token.txt"
        token_file = args.token_file or os.environ.get("TELEGRAM_BOT_TOKEN_FILE") or str(default_token_file)
        token = (
            args.token
            or os.environ.get("TELEGRAM_BOT_TOKEN")
            or _read_token_from_file(token_file)
        )
        if not token:
            print(
                "ខ្វះ Telegram bot token។ សូមប្រើ --token ឬ TELEGRAM_BOT_TOKEN "
                f"ឬដាក់ token ក្នុង file នេះ: {token_file}"
            )
            return
        if not _is_valid_telegram_token(token):
            print(f"Token format មិនត្រឹមត្រូវ។ សូមពិនិត្យម្តងទៀតក្នុង: {token_file}")
            return
        allowed_chat_ids = parse_id_list(args.allowed_chat_ids or os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS"))
        allowed_user_ids = parse_id_list(args.allowed_user_ids or os.environ.get("TELEGRAM_ALLOWED_USER_IDS"))
        bot = TelegramDownloadBot(
            token,
            args.download_dir,
            allowed_chat_ids=allowed_chat_ids,
            allowed_user_ids=allowed_user_ids,
        )
        bot.run()
        return

    if not PYQT_AVAILABLE:
        print(f"PyQt5 is required for desktop UI mode: {PYQT_IMPORT_ERROR}")
        return

    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
