"""Five small single-series line charts (one metric each), drawn with PyQtGraph.

Design rules: one accent colour for every chart (each chart is one series, its title names
it, so no legend); 2 px lines; recessive grid and axes; one y-axis per chart; a hover
crosshair with a readout of the nearest second's value."""
from __future__ import annotations

from typing import Optional

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QVBoxLayout, QWidget

from ..ui import palette as P

pg.setConfigOptions(antialias=True, background=P.PANEL, foreground=P.MUTE)

# key, title, unit, value getter, decimals
CHARTS = [
    ("thr", "Throughput", "kbit/s", lambda s: s.throughput_kbps, 1),
    ("rtt", "RTT (per-second mean)", "ms", lambda s: s.rtt_avg_ms, 3),
    ("loss", "Packet loss", "%", lambda s: s.loss_pct, 2),
    ("jit", "Jitter", "ms", lambda s: s.jitter_ms, 3),
    ("pps", "Packet rate (received)", "pps", lambda s: s.pps_rx, 0),
]


class MetricChart(QFrame):
    def __init__(self, title: str, unit: str, decimals: int, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("card")
        self.unit, self.decimals = unit, decimals
        self.xs: list[float] = []
        self.ys: list[float] = []

        head = QLabel(f"<b>{title}</b> <span style='color:{P.MUTE}'>· {unit}</span>")
        head.setObjectName("chartTitle")
        self.readout = QLabel("")
        self.readout.setObjectName("muted")
        self.readout.setAlignment(Qt.AlignmentFlag.AlignRight)

        self.plot = pg.PlotWidget()
        self.plot.setMinimumHeight(190)
        self.plot.setMaximumHeight(240)
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.hideButtons()
        pi = self.plot.getPlotItem()
        pi.showGrid(x=False, y=True, alpha=0.18)
        pi.setLabel("bottom", "time", units="s")
        tick_font = QFont("Segoe UI", 8)
        for ax in ("left", "bottom"):
            axis = pi.getAxis(ax)
            axis.setPen(pg.mkPen(P.LINE))
            axis.setTextPen(pg.mkPen(P.MUTE))
            axis.setStyle(tickFont=tick_font)
            axis.label.setFont(tick_font)
        self.curve = pi.plot([], [], pen=pg.mkPen(P.ACCENT, width=2),
                             symbol="o", symbolSize=0, connect="finite")
        self.marker = pg.ScatterPlotItem(size=9, pen=pg.mkPen(P.PANEL, width=2), brush=pg.mkBrush(P.ACCENT))
        pi.addItem(self.marker)
        self.vline = pg.InfiniteLine(angle=90, pen=pg.mkPen(P.MUTE, width=1, style=Qt.PenStyle.DashLine))
        self.vline.hide()
        pi.addItem(self.vline, ignoreBounds=True)
        self.plot.scene().sigMouseMoved.connect(self._on_mouse)

        top = QGridLayout()
        top.addWidget(head, 0, 0)
        top.addWidget(self.readout, 0, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.addLayout(top)
        lay.addWidget(self.plot)

    def clear(self) -> None:
        self.xs, self.ys = [], []
        self.curve.setData([], [])
        self.marker.setData([], [])
        self.readout.setText("")

    def append(self, x: float, y: Optional[float]) -> None:
        self.xs.append(x)
        self.ys.append(float("nan") if y is None else y)
        self._redraw()

    def set_data(self, xs: list[float], ys: list[Optional[float]]) -> None:
        self.xs = list(xs)
        self.ys = [float("nan") if y is None else y for y in ys]
        self._redraw()

    def _redraw(self) -> None:
        self.curve.setData(self.xs, self.ys)
        finite = [y for y in self.ys if y == y]
        if finite:
            lo, hi = min(finite + [0.0]), max(finite)
            pad = (hi - lo) * 0.15 or 1.0
            self.plot.setYRange(lo, hi + pad, padding=0)
        if self.xs:
            self.plot.setXRange(0, max(self.xs[-1], 5), padding=0.02)
        self.marker.setData([], [])
        if not self.vline.isVisible() and self.xs and self.ys[-1] == self.ys[-1]:
            self.readout.setText(self._fmt(self.xs[-1], self.ys[-1]))

    def _fmt(self, x: float, y: float) -> str:
        return f"t = {int(x)} s · {y:.{self.decimals}f} {self.unit}"

    def _on_mouse(self, pos) -> None:
        vb = self.plot.getPlotItem().vb
        if not self.xs or not self.plot.sceneBoundingRect().contains(pos):
            self._hide_hover()
            return
        x = vb.mapSceneToView(pos).x()
        i = min(range(len(self.xs)), key=lambda k: abs(self.xs[k] - x))
        y = self.ys[i]
        if y != y:
            self._hide_hover()
            self.readout.setText(f"t = {int(self.xs[i])} s · no data")
            return
        self.vline.setPos(self.xs[i])
        self.vline.show()
        self.marker.setData([self.xs[i]], [y])
        self.readout.setText(self._fmt(self.xs[i], y))

    def _hide_hover(self) -> None:
        self.vline.hide()
        self.marker.setData([], [])

    def leaveEvent(self, e) -> None:   # restore "latest value" readout
        self._hide_hover()
        if self.xs and self.ys[-1] == self.ys[-1]:
            self.readout.setText(self._fmt(self.xs[-1], self.ys[-1]))
        super().leaveEvent(e)


class ChartGrid(QWidget):
    """The five charts in a 2-column grid.

    Seconds at or after the test duration are the 1 s drain (only the last echoes arrive),
    so they are not drawn: the end of every line would otherwise dive towards zero. The
    statistics exclude them for the same reason."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.duration_s: Optional[int] = None
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        self.charts: dict[str, MetricChart] = {}
        self._getters = {}
        for i, (key, title, unit, getter, dec) in enumerate(CHARTS):
            c = MetricChart(title, unit, dec)
            self.charts[key] = c
            self._getters[key] = getter
            grid.addWidget(c, i // 2, i % 2)

    def clear(self) -> None:
        for c in self.charts.values():
            c.clear()

    def _in_test(self, sample) -> bool:
        return self.duration_s is None or sample.t_s < self.duration_s

    def append(self, sample) -> None:
        if not self._in_test(sample):
            return
        for key, c in self.charts.items():
            c.append(sample.t_s, self._getters[key](sample))

    def set_samples(self, samples) -> None:
        samples = [s for s in samples if self._in_test(s)]
        for key, c in self.charts.items():
            c.set_data([s.t_s for s in samples], [self._getters[key](s) for s in samples])
