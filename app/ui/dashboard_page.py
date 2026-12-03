"""Dashboard: server status (UDP PROBE), server settings, latest test and its KPIs."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..db.database import Database
from .widgets import Card, KeyValueGrid, KpiCard, fmt, fmt_rate, loss_text, restyle


class DashboardPage(QWidget):
    probe_requested = Signal()

    def __init__(self, db: Database, settings: dict):
        super().__init__()
        self.db = db
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        head = QHBoxLayout()
        title = QLabel("Dashboard")
        title.setObjectName("h1")
        self.pill = QLabel("Not checked yet")
        self.pill.setObjectName("pillWait")
        self.check = QPushButton("Check server")
        self.check.clicked.connect(self.probe_requested)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.pill)
        head.addWidget(self.check)
        root.addLayout(head)

        info = Card()
        kv = KeyValueGrid()
        self.kv = kv
        kv.add("Server IP", settings["server_ip"])
        kv.add("Port", str(settings["server_port"]))
        kv.add("Protocol", "UDP echo (connectionless: reachability is tested with PROBE packets)")
        kv.add("Latest test", "No tests yet")
        il = QVBoxLayout(info)
        il.setContentsMargins(16, 14, 16, 14)
        il.addLayout(kv)
        root.addWidget(info)

        kpis = QHBoxLayout()
        kpis.setSpacing(12)
        self.k_rtt = KpiCard("RTT mean")
        self.k_p95 = KpiCard("RTT P95")
        self.k_loss = KpiCard("Packet loss")
        self.k_thr = KpiCard("Throughput mean")
        self.k_jit = KpiCard("Jitter")
        for k in (self.k_rtt, self.k_p95, self.k_loss, self.k_thr, self.k_jit):
            kpis.addWidget(k)
        root.addLayout(kpis)
        note = QLabel("KPIs are from the most recent saved session. Start one from New Test.")
        note.setObjectName("muted")
        root.addWidget(note)
        root.addStretch(1)

    def set_server(self, ip: str, port: int) -> None:
        self.kv.set("Server IP", ip)
        self.kv.set("Port", str(port))

    def set_probe_state(self, state: str, text: str) -> None:
        """state: 'ok', 'bad' or 'wait'."""
        self.pill.setText(text)
        restyle(self.pill, {"ok": "pillOk", "bad": "pillBad"}.get(state, "pillWait"))
        self.check.setEnabled(state != "wait")

    def refresh(self) -> None:
        rows = self.db.list_sessions()
        if not rows:
            return
        s = rows[0]
        self.kv.set("Latest test", f"#{s['id']} · {s['status']} · {s['duration_s']} s · {s['rate_pps']} pps · "
                                   f"{s['packet_size']} B · {s['note'] or 'no note'}")
        stats = self.db.load_session(s["id"])["statistics"]
        rtt = stats.get("rtt_ms") or {}
        self.k_rtt.set(fmt(rtt.get("mean"), 2, "ms"))
        self.k_p95.set(fmt(rtt.get("p95"), 2, "ms"))
        self.k_loss.set(loss_text(s["packets_sent"] or 0, s["packets_received"] or 0))
        self.k_thr.set(fmt_rate((stats.get("throughput_kbps") or {}).get("mean")))
        self.k_jit.set(fmt((stats.get("jitter_ms") or {}).get("mean"), 3, "ms"))
