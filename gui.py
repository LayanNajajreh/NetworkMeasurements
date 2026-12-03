import json
import os
import queue
import shutil
import socket
import sys
import threading
import time
import unicodedata
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import QProcess, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QProgressBar,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

WINDOW_PORT = 5006
TOOL = Path(__file__).parent / "c" / "build" / ("network_measurements.exe" if os.name == "nt" else "network_measurements")
HISTORY = 120
BLUE, RED, GREEN, ORANGE, GRAY = "#2563eb", "#dc2626", "#16a34a", "#ea580c", "#9ca3af"

pg.setConfigOption("background", "w")
pg.setConfigOption("foreground", "#374151")
pg.setConfigOptions(antialias=True)

STYLE = """
QWidget { background: #ffffff; color: #111827; }
QLabel#title { font-size: 16pt; font-weight: 600; }
QLabel#muted { color: #6b7280; }
QLabel#section { font-weight: 600; }
QFrame#card { border: 1px solid #e5e7eb; border-radius: 8px; }
QLabel#value { font-size: 18pt; font-weight: 600; }
QPushButton { border: 1px solid #d1d5db; border-radius: 6px; padding: 6px 14px; background: #f9fafb; }
QPushButton:hover { background: #f3f4f6; }
QPushButton#primary { background: #2563eb; color: white; border: none; }
QPushButton#primary:hover { background: #1d4ed8; }
QLineEdit { border: 1px solid #d1d5db; border-radius: 6px; padding: 5px; }
QListWidget { border: 1px solid #e5e7eb; border-radius: 8px; font-family: Consolas; font-size: 9pt; }
QTableWidget { border: 1px solid #e5e7eb; border-radius: 8px; gridline-color: #f3f4f6; }
QHeaderView::section { background: #f9fafb; border: none; border-bottom: 1px solid #e5e7eb; padding: 4px; font-weight: 600; }
QProgressBar { border: 1px solid #e5e7eb; border-radius: 6px; height: 16px; text-align: center; }
QProgressBar::chunk { background: #2563eb; border-radius: 5px; }
"""

def mb(n):
    return f"{n / 1048576:.2f} MB"

def english_name(name):
    stem, ext = os.path.splitext(name)
    keep = lambda c: 32 <= ord(c) < 127 and c not in '"\\/:*?<>|'
    stem = "".join(c if keep(c) else " " for c in stem if unicodedata.category(c) != "Cf")
    stem = " ".join(stem.split()).strip(" -_.")
    if not any(c.isalnum() for c in stem):
        stem = time.strftime("file_%Y%m%d_%H%M%S")
    return stem + "".join(c for c in ext if keep(c))

def free_path(folder, name):
    path, n = folder / name, 1
    while path.exists():
        path = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return path

class Card(QFrame):

    def __init__(self, title, unit):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        t = QLabel(title); t.setObjectName("muted")
        self.value = QLabel("-"); self.value.setObjectName("value")
        u = QLabel(unit); u.setObjectName("muted")
        for w in (t, self.value, u):
            lay.addWidget(w)

    def set(self, text):
        self.value.setText(text)

class Chart(pg.PlotWidget):

    def __init__(self, title, unit, lines):
        super().__init__()
        self.setTitle(title, size="10pt")
        self.setLabel("left", unit)
        self.getAxis("left").enableAutoSIPrefix(False)
        self.setLabel("bottom", "time (s)")
        self.showGrid(x=True, y=True, alpha=0.15)
        self.setMouseEnabled(False, False)
        self.addLegend(offset=(-10, 10)) if len(lines) > 1 else None
        self.data = {}
        for name, color in lines:
            curve = self.plot([], [], pen=pg.mkPen(color, width=2), name=name)
            self.data[name] = (curve, [], [])

    def add(self, name, x, y):
        curve, xs, ys = self.data[name]
        xs.append(x); ys.append(y)
        while xs and xs[0] < x - HISTORY:
            xs.pop(0); ys.pop(0)
        curve.setData(xs, ys)
        top = max((max(v) for _, _, v in self.data.values() if v), default=0)
        self.setYRange(0, top * 1.25 or 1)
        self.setXRange(max(0, x - HISTORY), max(HISTORY, x))

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Network Measurements - response time, throughput and statistics")
        self.resize(1250, 900)
        self.t0 = time.monotonic()
        self.last_report = 0
        self.total = None
        self.tool = None
        self.tftp = None
        self.server_files = None
        self.tftp_size = 0

        title = QLabel("Network Measurements"); title.setObjectName("title")
        sub = QLabel("Measures the connection between any UDP client and its server"); sub.setObjectName("muted")
        self.listen = QLineEdit("69"); self.listen.setFixedWidth(60)
        self.ip = QLineEdit("192.168.56.20"); self.ip.setFixedWidth(130)
        self.port = QLineEdit("69"); self.port.setFixedWidth(60)
        self.start_btn = QPushButton("Start"); self.start_btn.setObjectName("primary")
        self.status = QLabel("Stopped"); self.status.setObjectName("muted")
        head = QHBoxLayout()
        names = QVBoxLayout(); names.addWidget(title); names.addWidget(sub)
        head.addLayout(names); head.addStretch()
        for w in (QLabel("Listen on port"), self.listen, QLabel("  Server"), self.ip, QLabel(":"), self.port,
                  self.start_btn):
            head.addWidget(w)
        head.addSpacing(10); head.addWidget(self.status)

        self.cards = {
            "rt": Card("Response time", "ms (average this second)"),
            "speed": Card("Throughput", "Mbit/s (both directions)"),
            "req": Card("Requests", "per second"),
            "resent": Card("Lost / resent", "packets in total"),
            "data": Card("Data", "in total"),
        }
        cards = QHBoxLayout()
        for c in self.cards.values():
            cards.addWidget(c)

        self.stats = {}
        grid_stats = QGridLayout()
        names = [("req", "Requests"), ("resp", "Answers"), ("resent", "Resent"), ("client", "Client"),
                 ("rt_min", "Response time min"), ("rt_avg", "Response time avg"), ("rt_max", "Response time max"),
                 ("jitter", "Jitter"), ("up", "Sent to server"), ("down", "Received from server")]
        for i, (key, text) in enumerate(names):
            label = QLabel(text); label.setObjectName("muted")
            self.stats[key] = QLabel("-")
            grid_stats.addWidget(label, i // 5 * 2, i % 5)
            grid_stats.addWidget(self.stats[key], i // 5 * 2 + 1, i % 5)
        stats_box = QFrame(); stats_box.setObjectName("card"); stats_box.setLayout(grid_stats)

        self.upload_btn = QPushButton("Upload file to server...")
        self.download_btn = QPushButton("Download file from server...")
        self.now_label = QLabel("Example app: TFTP. The client talks to this PC (127.0.0.1:69), the tool passes it on.")
        self.now_label.setObjectName("muted")
        self.progress = QProgressBar(); self.progress.setValue(0)
        app_row = QHBoxLayout()
        app_row.addWidget(self.upload_btn); app_row.addWidget(self.download_btn); app_row.addSpacing(16)
        app_row.addWidget(self.now_label, 1)

        self.charts = {
            "speed": Chart("Throughput", "Mbit/s", [("to server", BLUE), ("from server", GREEN)]),
            "rt": Chart("Response time", "ms", [("average", RED), ("max", GRAY)]),
            "req": Chart("Requests per second", "requests", [("requests", BLUE)]),
            "resent": Chart("Lost / resent packets", "packets per second", [("resent", ORANGE)]),
        }
        grid = QGridLayout()
        for i, c in enumerate(self.charts.values()):
            grid.addWidget(c, i // 2, i % 2)

        self.log = QListWidget()
        cols = ["Time", "File", "Direction", "Size", "Duration", "Throughput", "Response time", "Packets", "Resent"]
        self.files = QTableWidget(0, len(cols))
        self.files.setHorizontalHeaderLabels(cols)
        self.files.verticalHeader().setVisible(False)
        self.files.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.files.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.files.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.files.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        bottom = QHBoxLayout()
        for text, widget, stretch in (("Transferred files", self.files, 3), ("Activity", self.log, 2)):
            col = QVBoxLayout()
            label = QLabel(text); label.setObjectName("section")
            col.addWidget(label); col.addWidget(widget)
            widget.setFixedHeight(170)
            bottom.addLayout(col, stretch)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.addLayout(head); lay.addSpacing(6); lay.addLayout(cards)
        sec = QLabel("Statistics since Start"); sec.setObjectName("section")
        lay.addWidget(sec); lay.addWidget(stats_box)
        lay.addLayout(app_row); lay.addWidget(self.progress)
        lay.addLayout(grid, 1)
        lay.addLayout(bottom)

        self.start_btn.clicked.connect(self.start_stop)
        self.upload_btn.clicked.connect(self.upload)
        self.download_btn.clicked.connect(self.download)

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("", WINDOW_PORT))
        self.inbox = queue.Queue()
        threading.Thread(target=self.receive, daemon=True).start()
        self.fast = QTimer(self); self.fast.timeout.connect(self.poll); self.fast.start(50)
        self.second = QTimer(self); self.second.timeout.connect(self.check_alive); self.second.start(1000)
        self.start_stop()

    def now(self):
        return time.monotonic() - self.t0

    def add_log(self, text):
        self.log.addItem(time.strftime("%H:%M:%S  ") + text)
        self.log.scrollToBottom()

    def start_stop(self):
        if self.tool:
            self.tool.finished.disconnect()
            self.tool.kill()
            self.tool.waitForFinished(2000)
            self.tool = None
            self.start_btn.setText("Start")
            self.add_log("Stopped measuring")
            return
        args = [self.listen.text().strip(), self.ip.text().strip(), self.port.text().strip()]
        self.tool = QProcess(self)
        self.tool.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.tool.finished.connect(self.tool_ended)
        self.tool.start(str(TOOL), args)
        if not self.tool.waitForStarted(3000):
            self.add_log(f"Cannot start {TOOL} (build it: mingw32-make -C c)")
            self.tool = None
            return
        self.start_btn.setText("Stop")
        self.total = None
        self.add_log(f"Measuring: clients -> UDP {args[0]} on this PC -> server {args[1]}:{args[2]}")

    def tool_ended(self, *_):
        if self.tool:
            self.add_log("The tool stopped: " + bytes(self.tool.readAll()).decode(errors="replace").strip())
            self.tool = None
            self.start_btn.setText("Start")

    def receive(self):

        while True:
            try:
                data, _ = self.sock.recvfrom(4096)
            except ConnectionResetError:
                continue
            except OSError:
                return
            self.inbox.put(data)

    def poll(self):
        while not self.inbox.empty():
            data = self.inbox.get()
            if data[:1] == b"{":
                r = json.loads(data)
                {"start": self.on_start, "done": self.on_done}.get(r.get("ev"), self.on_report)(r)
            elif data[:5] == b"FILES":
                lines = data.decode(errors="replace").split("\n")[1:]
                self.server_files = [(n, int(s)) for n, s in (ln.rsplit("|", 1) for ln in lines if "|" in ln)]

    def check_alive(self):
        alive = time.monotonic() - self.last_report < 2.5
        self.status.setText("Measuring" if alive else "Stopped")
        self.status.setStyleSheet(f"color: {GREEN if alive else RED}; font-weight: 600;")

    def on_report(self, r):
        self.last_report = time.monotonic()
        self.total = r
        x = self.now()
        up = r["up"] * 8 / 1e6
        down = r["down"] * 8 / 1e6
        self.charts["speed"].add("to server", x, up)
        self.charts["speed"].add("from server", x, down)
        self.charts["req"].add("requests", x, r["req"])
        self.charts["resent"].add("resent", x, r["resent"])
        if r["rt_ms"] > 0:
            self.charts["rt"].add("average", x, r["rt_ms"])
            self.charts["rt"].add("max", x, r["rt_max_ms"])
            self.cards["rt"].set(f"{r['rt_ms']:.3f}")
        self.cards["speed"].set(f"{up + down:.2f}")
        self.cards["req"].set(str(r["req"]))
        self.cards["resent"].set(str(r["all_resent"]))
        self.cards["data"].set(mb(r["all_up"] + r["all_down"]))

        s = self.stats
        s["req"].setText(str(r["all_req"])); s["resp"].setText(str(r["all_resp"]))
        s["resent"].setText(str(r["all_resent"])); s["client"].setText(r["client"])
        s["rt_min"].setText(f"{r['all_rt_min_ms']:.3f} ms"); s["rt_avg"].setText(f"{r['all_rt_ms']:.3f} ms")
        s["rt_max"].setText(f"{r['all_rt_max_ms']:.3f} ms"); s["jitter"].setText(f"{r['all_jitter_ms']:.3f} ms")
        s["up"].setText(mb(r["all_up"])); s["down"].setText(mb(r["all_down"]))

        if r["req"] or r["resp"]:
            self.add_log(f"{r['req']} requests, {r['resp']} answers, response time {r['rt_ms']:.3f} ms "
                         f"(max {r['rt_max_ms']:.3f}), {up + down:.2f} Mbit/s, {r['resent']} resent")
        if r.get("file"):
            verb = {"upload": "Uploading", "download": "Downloading"}.get(r["dir"], "Passing")
            self.now_label.setText(f"{verb} '{r['file']}' ... {mb(r['file_bytes'])} so far")
            if self.tftp and self.tftp_size:
                self.progress.setRange(0, 100)
                self.progress.setValue(min(99, int(100 * r["file_bytes"] / self.tftp_size)))
            else:
                self.progress.setRange(0, 0)

    def on_start(self, r):
        self.last_report = time.monotonic()
        verb = {"upload": "Uploading", "download": "Downloading"}.get(r["dir"], "Passing")
        self.now_label.setText(f"{verb} '{r['name']}' ({r['client']} <-> {self.ip.text().strip()}) ...")
        self.progress.setRange(0, 100); self.progress.setValue(0)
        self.add_log(f"Started {r['dir']} of '{r['name']}' from {r['client']}")

    def on_done(self, r):
        self.last_report = time.monotonic()
        text = (f"{r['dir']} '{r['name']}': {mb(r['size'])} in {r['secs']:.2f} s = {r['mbps']:.2f} Mbit/s, "
                f"response time {r['rt_ms']:.3f} ms, {r['resent']} resent")
        self.add_log("Finished " + text)
        self.now_label.setText("Last transfer: " + text)
        self.progress.setRange(0, 100); self.progress.setValue(100)
        row = self.files.rowCount()
        self.files.insertRow(row)
        values = [time.strftime("%H:%M:%S"), r["name"], r["dir"], f"{mb(r['size'])}  ({r['size']:,} B)",
                  f"{r['secs']:.2f} s", f"{r['mbps']:.2f} Mbit/s", f"{r['rt_ms']:.3f} ms",
                  f"{r['req']} / {r['resp']}", str(r["resent"])]
        for c, v in enumerate(values):
            self.files.setItem(row, c, QTableWidgetItem(v))
        self.files.scrollToBottom()

    def run_tftp(self, args, what, size):
        exe = shutil.which("tftp")
        if not exe:
            self.add_log("Windows TFTP client is not enabled (see README: dism /online /Enable-Feature /FeatureName:TFTP)")
            return
        if not self.tool:
            self.add_log("Press Start first, so the tool is in the middle")
            return
        self.tftp_size = size
        self.progress.setRange(0, 100); self.progress.setValue(0)
        self.now_label.setText(f"Running: {what} ...")
        self.tftp = QProcess(self)
        self.tftp.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.tftp.finished.connect(lambda code, _s: self.tftp_done(code, what))
        self.tftp.start(exe, ["-i", "127.0.0.1"] + args)

    def tftp_done(self, code, what):
        if code != 0:
            text = f"FAILED: {what}: " + bytes(self.tftp.readAll()).decode(errors="replace").strip()
            self.now_label.setText(text)
            self.add_log(text)
        self.tftp = None

    def upload(self):
        path, _ = QFileDialog.getOpenFileName(self, "File to upload to the server")
        if path:
            name = english_name(Path(path).name)
            if name != Path(path).name:
                self.add_log(f"Windows tftp accepts only English file names: '{Path(path).name}' is sent as '{name}'")
            self.run_tftp(["PUT", path, name], f"upload {name}", os.path.getsize(path))

    def download(self):
        self.server_files = None
        self.sock.sendto(b"LIST", (self.ip.text().strip(), WINDOW_PORT))
        end = time.monotonic() + 2
        while self.server_files is None and time.monotonic() < end:
            QApplication.processEvents()
            self.poll()
            time.sleep(0.02)
        if self.server_files is None:
            self.add_log("The server did not answer the file list request (is it running?)")
            return
        if not self.server_files:
            self.add_log("There are no files on the server yet - upload one first")
            return
        items = [f"{name}    ({mb(size)})" for name, size in self.server_files]
        choice, ok = QInputDialog.getItem(self, "Download", "Choose a file on the server:", items, 0, False)
        if ok:
            name, size = self.server_files[items.index(choice)]
            target = free_path(Path.home() / "Downloads", name)
            self.run_tftp(["GET", name, str(target)], f"download {name} to {target}", size)

    def closeEvent(self, e):
        if self.tool:
            self.tool.finished.disconnect()
            self.tool.kill()
            self.tool.waitForFinished(2000)
        super().closeEvent(e)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 9))
    app.setStyleSheet(STYLE)
    w = Window()
    w.show()
    sys.exit(app.exec())
