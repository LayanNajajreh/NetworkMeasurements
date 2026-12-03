"""NetMetrics desktop app.   .\\.venv\\Scripts\\python -m app.main"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .config import load_settings
from .db.database import Database


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("NetMetrics")
    app.setStyleSheet((Path(__file__).parent / "ui" / "theme.qss").read_text(encoding="utf-8"))

    from .ui.main_window import MainWindow   # after QApplication: pyqtgraph needs it

    settings = load_settings()
    db = Database(settings["db_path"])
    db.mark_interrupted()
    win = MainWindow(db, settings)
    win.show()
    code = app.exec()
    db.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
