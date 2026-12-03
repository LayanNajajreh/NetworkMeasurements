"""CSV export of one saved session (for the report, Excel, or matplotlib)."""
from __future__ import annotations

import csv
from pathlib import Path

from ..db.database import SAMPLE_COLS, STAT_COLS, Database


def _write(path: Path, header: list[str], rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def export_session(db: Database, session_id: int, out_dir: Path) -> list[Path]:
    data = db.load_session(session_id)
    if data is None:
        raise KeyError(f"no session {session_id}")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"session_{session_id}"

    session_path = out_dir / f"{stem}_info.csv"
    _write(session_path, ["field", "value"], data["session"].items())

    samples_path = out_dir / f"{stem}_samples.csv"
    _write(samples_path, list(SAMPLE_COLS), ([s[c] for c in SAMPLE_COLS] for s in data["samples"]))

    stats_path = out_dir / f"{stem}_statistics.csv"
    _write(stats_path, ["metric", *STAT_COLS],
           ([m, *(s[c] for c in STAT_COLS)] for m, s in data["statistics"].items()))

    packets_path = out_dir / f"{stem}_packets.csv"
    _write(packets_path, ["seq", "send_us", "recv_us", "rtt_us", "status"],
           ([p["seq"], p["send_us"], p["recv_us"], p["rtt_us"], p["status"]]
            for p in db.load_packets(session_id)))

    return [session_path, samples_path, stats_path, packets_path]
