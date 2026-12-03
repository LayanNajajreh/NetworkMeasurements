"""GUI smoke test (offscreen): run a fake test through the real window and check what was saved.
Skipped when PySide6 is not installed (run it from the .venv)."""
import os
import tempfile
import unittest
from pathlib import Path

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
except ImportError:   # pragma: no cover
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class GuiSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from app.config import load_settings
        from app.db.database import Database
        from app.ui.main_window import FAKE_CLIENT, MainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "gui.db")
        settings = load_settings()
        settings["client_path"] = FAKE_CLIENT
        self.win = MainWindow(self.db, settings)

    def tearDown(self):
        self.win.close()
        self.db.close()
        self.tmp.cleanup()

    def _wait_for(self, cond, timeout_ms=15000):
        loop = QEventLoop()
        timer = QTimer()
        timer.timeout.connect(lambda: cond() and loop.quit())
        timer.start(50)
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()
        timer.stop()
        return cond()

    def test_run_saves_and_updates_screens(self):
        from app.core.session import TestConfig
        results = []
        self.win.runner.finished.connect(results.append)
        cfg = TestConfig("127.0.0.1", duration_s=5, note="gui smoke",
                         extra_args=["--fast", "--loss", "0.05", "--seed", "2"])
        self.win.start_test(cfg, True)
        self.assertEqual(self.win.stack.currentIndex(), 2)          # switched to Live
        self.assertTrue(self._wait_for(lambda: results), "test did not finish")
        r = results[0]
        self.assertEqual(r.status, "completed")
        self.assertEqual(r.summary["totals"]["sent"], 500)
        self.assertEqual(self.win.history.table.rowCount(), 1)
        self.assertEqual(len(self.win.live.charts.charts["thr"].xs), 5)   # drain second not drawn
        self.assertIn("gui smoke", self.win.stats.subtitle.text())
        self.assertTrue(self.win.new_test.start_btn.isEnabled())

    def test_invalid_form_shows_error(self):
        self.win.new_test.ip.setText("")
        self.win.new_test._start()
        self.assertIn("server_ip", self.win.new_test.errors.text())
        self.assertFalse(self.win.runner.running)

    def test_probe_reports_reachable(self):
        self.win.probe()
        self.assertTrue(self._wait_for(lambda: self.win.dashboard.pill.objectName() != "pillWait"))
        self.assertEqual(self.win.dashboard.pill.objectName(), "pillOk")


if __name__ == "__main__":
    unittest.main()
