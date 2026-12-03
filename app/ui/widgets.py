"""Small shared widgets and formatters for the screens."""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QVBoxLayout, QWidget

from ..core.aggregator import Sample
from ..db.database import SAMPLE_COLS


def fmt(v, digits: int = 3, unit: str = "") -> str:
    if v is None:
        return "—"
    return f"{v:,.{digits}f}{(' ' + unit) if unit else ''}"


def fmt_rate(kbps: Optional[float]) -> str:
    if kbps is None:
        return "—"
    return f"{kbps / 1000:,.2f} Mbit/s" if kbps >= 1000 else f"{kbps:,.1f} kbit/s"


def fmt_bytes(n: Optional[int]) -> str:
    if n is None:
        return "—"
    for unit, size in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= size:
            return f"{n / size:.2f} {unit}"
    return f"{n} B"


def loss_text(sent: int, received: int) -> str:
    if not sent:
        return "—"
    lost = sent - received
    return f"{100 * lost / sent:.2f} %"


def samples_from_rows(rows: list[dict]) -> list[Sample]:
    return [Sample(**{c: r[c] for c in SAMPLE_COLS}) for r in rows]


def restyle(widget: QWidget, object_name: str) -> None:
    """Change a widget's objectName and re-apply the stylesheet rules for it."""
    widget.setObjectName(object_name)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class Card(QFrame):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("card")


class KpiCard(Card):
    def __init__(self, label: str, value: str = "—", parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        self.label = QLabel(label)
        self.label.setObjectName("kpiLabel")
        self.value = QLabel(value)
        self.value.setObjectName("kpiValue")
        lay.addWidget(self.label)
        lay.addWidget(self.value)

    def set(self, text: str) -> None:
        self.value.setText(text)


class KeyValueGrid(QGridLayout):
    """Two-column 'label: value' grid."""

    def __init__(self):
        super().__init__()
        self.setHorizontalSpacing(18)
        self.setVerticalSpacing(6)
        self._values: dict[str, QLabel] = {}

    def add(self, key: str, value: str = "—") -> QLabel:
        row = self.rowCount()
        k = QLabel(key)
        k.setObjectName("muted")
        v = QLabel(value)
        v.setWordWrap(True)
        self.addWidget(k, row, 0)
        self.addWidget(v, row, 1)
        self.setColumnStretch(1, 1)
        self._values[key] = v
        return v

    def set(self, key: str, value: str) -> None:
        self._values[key].setText(value)
