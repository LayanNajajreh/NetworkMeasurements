"""New Test: the test configuration form with range validation and presets."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from ..config import LIMITS, MODES
from ..core.session import TestConfig, validate
from .widgets import Card, fmt_rate

MODE_LABELS = [("latency", "Latency (50 pps, 64 B)"), ("custom", "Custom"),
               ("throughput", "Throughput (1000 pps, 1400 B)")]


class NewTestPage(QWidget):
    start_requested = Signal(object, bool)   # TestConfig, use_fake_client
    stop_requested = Signal()

    def __init__(self, settings: dict):
        super().__init__()
        self.settings = settings
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)
        title = QLabel("New test")
        title.setObjectName("h1")
        root.addWidget(title)

        card = Card()
        card.setMaximumWidth(820)
        form = QFormLayout(card)
        form.setContentsMargins(18, 16, 18, 16)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.ip = QLineEdit(settings["server_ip"])
        self.port = self._spin(1, 65535, settings["server_port"])
        self.mode = QComboBox()
        for key, label in MODE_LABELS:
            self.mode.addItem(label, key)
        self.mode.setCurrentIndex(1)
        self.duration = self._spin(*LIMITS["duration_s"], 30, " s")
        self.size = self._spin(*LIMITS["packet_size"], 512, " B")
        self.rate = self._spin(*LIMITS["rate_pps"], 100, " pps")
        self.note = QLineEdit()
        self.note.setPlaceholderText("Test condition, e.g. \"baseline, no netem\" or \"netem delay 50ms\"")
        self.fake = QCheckBox("Simulated network (fake client: no packets are sent)")

        form.addRow("Server IP", self.ip)
        form.addRow("Port", self.port)
        form.addRow("Test mode", self.mode)
        form.addRow(f"Duration ({LIMITS['duration_s'][0]}–{LIMITS['duration_s'][1]} s)", self.duration)
        form.addRow(f"Packet size ({LIMITS['packet_size'][0]}–{LIMITS['packet_size'][1]} bytes)", self.size)
        form.addRow(f"Sending rate ({LIMITS['rate_pps'][0]}–{LIMITS['rate_pps'][1]} pps)", self.rate)
        form.addRow("Note", self.note)
        form.addRow("", self.fake)
        root.addWidget(card)

        self.offered = QLabel()
        self.offered.setObjectName("muted")
        self.errors = QLabel()
        self.errors.setObjectName("error")
        self.errors.setWordWrap(True)
        root.addWidget(self.offered)
        root.addWidget(self.errors)

        buttons = QHBoxLayout()
        self.start_btn = QPushButton("Start test")
        self.start_btn.setObjectName("primary")
        self.stop_btn = QPushButton("Stop test")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.setEnabled(False)
        buttons.addWidget(self.start_btn)
        buttons.addWidget(self.stop_btn)
        buttons.addStretch(1)
        root.addLayout(buttons)
        root.addStretch(1)

        self.mode.currentIndexChanged.connect(self._apply_preset)
        for w in (self.size, self.rate, self.duration):
            w.valueChanged.connect(self._update_offered)
        self.start_btn.clicked.connect(self._start)
        self.stop_btn.clicked.connect(self.stop_requested)
        self._update_offered()

    @staticmethod
    def _spin(lo: int, hi: int, value: int, suffix: str = "") -> QSpinBox:
        s = QSpinBox()
        s.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)   # type a value or use the mouse wheel
        s.setRange(lo, hi)
        s.setValue(value)
        s.setSuffix(suffix)
        return s

    def _apply_preset(self) -> None:
        preset = MODES[self.mode.currentData()]
        if "rate_pps" in preset:
            self.rate.setValue(preset["rate_pps"])
            self.size.setValue(preset["packet_size"])

    def _update_offered(self) -> None:
        kbps = self.rate.value() * self.size.value() * 8 / 1000
        total = self.rate.value() * self.duration.value()
        self.offered.setText(f"Offered load: {self.rate.value()} × {self.size.value()} B × 8 = {fmt_rate(kbps)}"
                             f"  ·  {total:,} packets. Sizes above 1472 B are refused (they would fragment).")

    def config(self) -> TestConfig:
        return TestConfig(server_ip=self.ip.text().strip(), server_port=self.port.value(),
                          duration_s=self.duration.value(), packet_size=self.size.value(),
                          rate_pps=self.rate.value(), mode=self.mode.currentData(),
                          note=self.note.text().strip(), timeout_ms=self.settings["timeout_ms"])

    def _start(self) -> None:
        cfg = self.config()
        problems = validate(cfg)
        self.errors.setText("\n".join(problems))
        if not problems:
            self.start_requested.emit(cfg, self.fake.isChecked())

    def set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

    def show_error(self, text: str) -> None:
        self.errors.setText(text)
