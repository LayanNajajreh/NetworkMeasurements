"""Live: counters, progress and the five charts while a test runs; also replays saved sessions."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ..charts.live_charts import ChartGrid
from ..core.aggregator import Aggregator
from .widgets import KpiCard, fmt, samples_from_rows


class LivePage(QWidget):
    stop_requested = Signal()

    def __init__(self):
        super().__init__()
        self.agg: Aggregator | None = None
        self.duration = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        head = QHBoxLayout()
        self.title = QLabel("Live measurements")
        self.title.setObjectName("h1")
        self.time = QLabel("No test running")
        self.time.setObjectName("muted")
        self.stop_btn = QPushButton("Stop test")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_requested)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.time)
        head.addWidget(self.stop_btn)
        root.addLayout(head)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        root.addWidget(self.progress)

        kpis = QHBoxLayout()
        kpis.setSpacing(12)
        self.k_sent = KpiCard("Sent")
        self.k_rx = KpiCard("Received")
        self.k_lost = KpiCard("Lost")
        self.k_rtt = KpiCard("Last RTT")
        self.k_ooo = KpiCard("Out-of-order / dup")
        for k in (self.k_sent, self.k_rx, self.k_lost, self.k_rtt, self.k_ooo):
            kpis.addWidget(k)
        root.addLayout(kpis)

        self.hint = QLabel("Charts trail the counters by about 2 s: a second is drawn once all its "
                           "packets have either echoed or timed out (1 s).")
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        self.charts = ChartGrid()
        root.addWidget(self.charts)
        root.addStretch(1)

        # Counters refresh 4x per second instead of per packet (up to 2,000 events/s).
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._refresh_counters)

    # ---------------------------------------------------------------- live
    def begin(self, session_id: int, agg: Aggregator, duration_s: int) -> None:
        self.agg, self.duration = agg, duration_s
        self.title.setText(f"Live measurements · test #{session_id}")
        self.time.setText(f"0 s of {duration_s} s")
        self.progress.setValue(0)
        self.charts.clear()
        self.charts.duration_s = duration_s
        self.stop_btn.setEnabled(True)
        self.hint.show()
        self._refresh_counters()
        self.timer.start()

    def on_sample(self, sample) -> None:
        self.charts.append(sample)

    def end(self, result) -> None:
        self.timer.stop()
        self._refresh_counters()
        self.stop_btn.setEnabled(False)
        t = result.summary["totals"]
        self.time.setText(f"{result.status} · {t['sent']:,} sent · {t['loss_pct']:.2f} % lost")
        if result.status == "completed":
            self.progress.setValue(1000)

    def _refresh_counters(self) -> None:
        a = self.agg
        if a is None:
            return
        # The client reports `sent` once per second (tick), echoes arrive continuously:
        # never show fewer sent than packets already echoed or lost.
        self.k_sent.set(f"{max(a.sent, a.received + a.lost_events):,}")
        self.k_rx.set(f"{a.received:,}")
        self.k_lost.set(f"{a.lost_events:,}")
        self.k_rtt.set(fmt(a.last_rtt_ms, 3, "ms"))
        self.k_ooo.set(f"{a.out_of_order:,} / {a.duplicates:,}")
        if self.duration and self.timer.isActive():
            elapsed = min(a.elapsed_s, self.duration)
            self.progress.setValue(int(1000 * elapsed / self.duration))
            self.time.setText(f"{elapsed} s of {self.duration} s" + (" · draining" if a.elapsed_s > self.duration else ""))

    # -------------------------------------------------------------- replay
    def show_saved(self, data: dict) -> None:
        """Redraw a saved session from its per-second samples."""
        if self.timer.isActive():
            return   # never replace a running test
        s = data["session"]
        self.agg = None
        self.title.setText(f"Saved session · test #{s['id']}")
        self.time.setText(f"{s['status']} · {s['started_at'].replace('T', ' ')} · {s['note'] or 'no note'}")
        self.progress.setValue(1000 if s["status"] == "completed" else 0)
        sent, rx = s["packets_sent"] or 0, s["packets_received"] or 0
        self.k_sent.set(f"{sent:,}")
        self.k_rx.set(f"{rx:,}")
        self.k_lost.set(f"{sent - rx:,}")
        rtt = (data["statistics"].get("rtt_ms") or {}).get("mean")
        self.k_rtt.label.setText("RTT mean")
        self.k_rtt.set(fmt(rtt, 3, "ms"))
        self.k_ooo.set(f"{s['out_of_order'] or 0:,} / {s['duplicates'] or 0:,}")
        self.hint.hide()
        self.charts.duration_s = s["duration_s"]
        self.charts.set_samples(samples_from_rows(data["samples"]))

    def prepare_live_labels(self) -> None:
        self.k_rtt.label.setText("Last RTT")
