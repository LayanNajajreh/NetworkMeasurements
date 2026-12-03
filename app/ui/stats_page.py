"""Statistics: the six statistics per measurement for one session, plus loss/order/data totals."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..db.database import STAT_COLS
from .widgets import Card, KeyValueGrid, fmt, fmt_bytes

METRICS = [("rtt_ms", "RTT (ms)", 3), ("jitter_ms", "Jitter |ΔRTT| (ms)", 3),
           ("throughput_kbps", "Throughput (kbit/s)", 1), ("pps_rx", "Packet rate rx (pps)", 1),
           ("iat_ms", "Inter-arrival (ms)", 3)]
HEADERS = ["n", "Min", "Max", "Mean", "Median", "Std dev", "P95"]


class StatsPage(QWidget):
    export_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.session_id: int | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        head = QHBoxLayout()
        self.title = QLabel("Statistical analysis")
        self.title.setObjectName("h1")
        self.export_btn = QPushButton("Export CSV")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(lambda: self.export_requested.emit(self.session_id))
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.export_btn)
        root.addLayout(head)
        self.subtitle = QLabel("Run a test, or open one from History.")
        self.subtitle.setObjectName("muted")
        root.addWidget(self.subtitle)

        self.table = QTableWidget(len(METRICS), len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.setVerticalHeaderLabels([m[1] for m in METRICS])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setFixedHeight(36 + 34 * len(METRICS))
        root.addWidget(self.table)
        dash = QLabel("— = not meaningful for that measurement (see the blueprint's statistics matrix). "
                      "Throughput and packet rate use per-second samples; the others use per-packet values.")
        dash.setObjectName("muted")
        dash.setWordWrap(True)
        root.addWidget(dash)

        card = Card()
        self.kv = KeyValueGrid()
        for key in ("Loss", "Direction", "Order", "Data", "Settings"):
            self.kv.add(key)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.addLayout(self.kv)
        root.addWidget(card)
        root.addStretch(1)

    def show_session(self, data: dict) -> None:
        s = data["session"]
        self.session_id = s["id"]
        self.export_btn.setEnabled(True)
        self.title.setText(f"Statistical analysis · test #{s['id']}")
        self.subtitle.setText(f"{s['status']} · started {s['started_at'].replace('T', ' ')} · "
                              f"{s['server_ip']}:{s['server_port']} · {s['note'] or 'no note'}")
        for r, (key, _label, digits) in enumerate(METRICS):
            st = data["statistics"].get(key) or {}
            for c, col in enumerate(STAT_COLS):
                v = st.get(col)
                text = str(v) if col == "n" and v is not None else fmt(v, digits)
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, item)

        sent, rx = s["packets_sent"] or 0, s["packets_received"] or 0
        lost = sent - rx
        pct = 100 * lost / sent if sent else 0
        self.kv.set("Loss", f"{lost:,} of {sent:,} packets ({pct:.2f} %)")
        srv = s["server_received"]
        self.kv.set("Direction", "server REPORT unavailable" if srv is None else
                    f"upstream (client→server) {sent - srv:,} · downstream (server→client) {srv - rx:,}")
        self.kv.set("Order", f"{s['duplicates'] or 0:,} duplicates · {s['out_of_order'] or 0:,} out-of-order")
        self.kv.set("Data", f"{fmt_bytes(sent * s['packet_size'])} sent · {fmt_bytes(rx * s['packet_size'])} received")
        self.kv.set("Settings", f"{s['mode']} · {s['duration_s']} s · {s['rate_pps']} pps · {s['packet_size']} B")
