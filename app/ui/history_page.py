"""History: every saved session; open, export or delete."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..db.database import Database
from .widgets import fmt, loss_text

COLUMNS = ["#", "Started", "Settings", "Note", "RTT mean (ms)", "Loss", "Status"]


class HistoryPage(QWidget):
    open_requested = Signal(int)
    export_requested = Signal(int)
    deleted = Signal(int)

    def __init__(self, db: Database):
        super().__init__()
        self.db = db
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel("Test history")
        title.setObjectName("h1")
        self.open_btn = QPushButton("Open")
        self.open_btn.setObjectName("primary")
        self.export_btn = QPushButton("Export CSV")
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("danger")
        head.addWidget(title)
        head.addStretch(1)
        for b in (self.open_btn, self.export_btn, self.delete_btn):
            head.addWidget(b)
        root.addLayout(head)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table)
        hint = QLabel("Double-click a row to open it in the Live (replayed from samples) and Statistics screens.")
        hint.setObjectName("muted")
        root.addWidget(hint)

        self.table.itemDoubleClicked.connect(lambda _i: self._open())
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.open_btn.clicked.connect(self._open)
        self.export_btn.clicked.connect(lambda: self._with_selected(self.export_requested.emit))
        self.delete_btn.clicked.connect(self._delete)
        self._update_buttons()

    def refresh(self) -> None:
        rows = self.db.list_sessions()
        self.table.setRowCount(len(rows))
        for r, s in enumerate(rows):
            values = [
                str(s["id"]),
                s["started_at"].replace("T", " "),
                f"{s['duration_s']} s · {s['rate_pps']} pps · {s['packet_size']} B",
                s["note"] or "",
                fmt(s["rtt_mean_ms"], 3),
                loss_text(s["packets_sent"] or 0, s["packets_received"] or 0),
                s["status"],
            ]
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                if c in (0, 4, 5):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setData(Qt.ItemDataRole.UserRole, s["id"])
                self.table.setItem(r, c, item)
        self._update_buttons()

    def _selected_id(self) -> int | None:
        items = self.table.selectedItems()
        return items[0].data(Qt.ItemDataRole.UserRole) if items else None

    def _with_selected(self, fn) -> None:
        sid = self._selected_id()
        if sid is not None:
            fn(sid)

    def _update_buttons(self) -> None:
        has = self._selected_id() is not None
        for b in (self.open_btn, self.export_btn, self.delete_btn):
            b.setEnabled(has)

    def _open(self) -> None:
        self._with_selected(self.open_requested.emit)

    def _delete(self) -> None:
        sid = self._selected_id()
        if sid is None:
            return
        answer = QMessageBox.question(self, "Delete session",
                                      f"Delete session #{sid} with all its samples, packets and statistics?\n"
                                      "This cannot be undone.")
        if answer == QMessageBox.StandardButton.Yes and self.db.delete_session(sid):
            self.refresh()
            self.deleted.emit(sid)
