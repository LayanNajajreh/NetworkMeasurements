"""Main window: sidebar navigation, the five stacked screens, and the test/probe runners."""
from __future__ import annotations

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from ..config import ROOT
from ..core.client_runner import ClientRunner, ProbeRunner
from ..core.export import export_session
from ..core.session import TestConfig
from ..db.database import Database
from .dashboard_page import DashboardPage
from .history_page import HistoryPage
from .live_page import LivePage
from .new_test_page import NewTestPage
from .stats_page import StatsPage

FAKE_CLIENT = ROOT / "tools" / "fake_client.py"
PAGES = ["Dashboard", "New Test", "Live", "Statistics", "History"]


class MainWindow(QMainWindow):
    def __init__(self, db: Database, settings: dict):
        super().__init__()
        self.db, self.settings = db, settings
        self.setWindowTitle("NetMetrics: Network Measurements and Statistical Analysis")
        self.resize(1280, 860)

        self.runner = ClientRunner(self)
        self.prober = ProbeRunner(self)

        self.dashboard = DashboardPage(db, settings)
        self.new_test = NewTestPage(settings)
        self.live = LivePage()
        self.stats = StatsPage()
        self.history = HistoryPage(db)

        # sidebar
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(200)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(12, 18, 12, 12)
        sl.setSpacing(4)
        brand = QLabel("Net<span style='color:#2ec4b6'>Metrics</span>")
        brand.setObjectName("brand")
        sub = QLabel("UDP measurements")
        sub.setObjectName("muted")
        sl.addWidget(brand)
        sl.addWidget(sub)
        sl.addSpacing(14)
        self.stack = QStackedWidget()
        self.nav = QButtonGroup(self)
        for i, (name, page) in enumerate(zip(PAGES, (self.dashboard, self.new_test, self.live,
                                                     self.stats, self.history))):
            b = QPushButton(name)
            b.setCheckable(True)
            self.nav.addButton(b, i)
            sl.addWidget(b)
            self.stack.addWidget(page)
        sl.addStretch(1)
        self.nav.idClicked.connect(self.go)

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(sidebar)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage(f"Database: {db.path}")

        # wiring
        self.dashboard.probe_requested.connect(self.probe)
        self.prober.result.connect(self._on_probe)
        self.new_test.start_requested.connect(self.start_test)
        self.new_test.stop_requested.connect(self.stop_test)
        self.live.stop_requested.connect(self.stop_test)
        self.runner.sample.connect(self.live.on_sample)
        self.runner.finished.connect(self._on_finished)
        self.runner.failed_to_start.connect(lambda msg: self.statusBar().showMessage(msg))
        self.history.open_requested.connect(self.open_session)
        self.history.export_requested.connect(self.export)
        self.history.deleted.connect(lambda _sid: self.dashboard.refresh())
        self.stats.export_requested.connect(self.export)

        self.dashboard.refresh()
        self.history.refresh()
        self.go(0)
        QTimer.singleShot(300, self.probe)

    def go(self, index: int) -> None:
        self.nav.button(index).setChecked(True)
        self.stack.setCurrentIndex(index)

    # ---------------------------------------------------------------- probe
    def probe(self) -> None:
        cfg = TestConfig(self.settings["server_ip"], self.settings["server_port"])
        self.dashboard.set_server(cfg.server_ip, cfg.server_port)
        self.dashboard.set_probe_state("wait", "Checking server…")
        self.prober.probe(cfg, self.settings["client_path"])

    def _on_probe(self, ok: bool, _rtt, message: str) -> None:
        self.dashboard.set_probe_state("ok" if ok else "bad", message)

    # ----------------------------------------------------------------- tests
    def start_test(self, cfg: TestConfig, use_fake: bool) -> None:
        client = FAKE_CLIENT if use_fake else self.settings["client_path"]
        try:
            sid = self.runner.start(self.db, cfg, client)
        except (ValueError, FileNotFoundError, RuntimeError) as exc:
            self.new_test.show_error(str(exc))
            return
        self.new_test.show_error("")
        self.new_test.set_running(True)
        self.live.prepare_live_labels()
        self.live.begin(sid, self.runner.session.agg, cfg.duration_s)
        self.statusBar().showMessage(f"Test #{sid} running: {' '.join(self.runner.session.command[1:])}")
        self.go(2)

    def stop_test(self) -> None:
        if self.runner.running:
            self.statusBar().showMessage("Stopping… partial results are saved as 'stopped'")
            self.runner.stop()

    def _on_finished(self, result) -> None:
        self.new_test.set_running(False)
        self.live.end(result)
        data = self.db.load_session(result.session_id)
        self.stats.show_session(data)
        self.history.refresh()
        self.dashboard.refresh()
        msg = f"Test #{result.session_id} {result.status}"
        if result.errors:
            msg += " · " + "; ".join(result.errors)
            if result.status == "failed":
                QMessageBox.warning(self, "Test failed", "\n".join(result.errors))
        self.statusBar().showMessage(msg)

    # --------------------------------------------------------------- history
    def open_session(self, sid: int) -> None:
        data = self.db.load_session(sid)
        if data is None:
            return
        self.stats.show_session(data)
        if self.runner.running:
            self.go(3)
            return
        self.live.show_saved(data)
        self.go(2)

    def export(self, sid: int) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Export CSV files to…", str(ROOT / "exports"))
        if not folder:
            return
        from pathlib import Path
        paths = export_session(self.db, sid, Path(folder))
        self.statusBar().showMessage(f"Exported {len(paths)} CSV files to {folder}")

    # ------------------------------------------------------------------ close
    def closeEvent(self, event) -> None:
        if self.runner.running:
            answer = QMessageBox.question(self, "Test running",
                                          "A test is still running. Stop it and save the partial results?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            loop = QEventLoop()
            self.runner.finished.connect(loop.quit)
            self.runner.stop()
            QTimer.singleShot(3000, loop.quit)
            loop.exec()
        super().closeEvent(event)
