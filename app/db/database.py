"""SQLite persistence: sessions, per-second samples, per-packet results and statistics."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

SCHEMA = Path(__file__).with_name("schema.sql")
SAMPLE_COLS = ("t_s", "sent", "received", "lost", "bytes_rx", "throughput_kbps",
               "rtt_avg_ms", "jitter_ms", "pps_tx", "pps_rx")
STAT_COLS = ("n", "min", "max", "mean", "median", "stddev", "p95")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA.read_text(encoding="utf-8"))

    def close(self) -> None:
        self.conn.close()

    # ------------------------------------------------------------------ writes
    def create_session(self, server_ip: str, server_port: int, mode: str, duration_s: int,
                       packet_size: int, rate_pps: int, note: str = "") -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO test_sessions (started_at, server_ip, server_port, mode, duration_s,"
                " packet_size, rate_pps, status, note) VALUES (?,?,?,?,?,?,?, 'running', ?)",
                (_now(), server_ip, server_port, mode, duration_s, packet_size, rate_pps, note or None))
        return int(cur.lastrowid)

    def add_sample(self, session_id: int, sample: dict) -> None:
        with self.conn:
            self.conn.execute(
                f"INSERT OR REPLACE INTO samples (session_id, {', '.join(SAMPLE_COLS)})"
                f" VALUES (?{', ?' * len(SAMPLE_COLS)})",
                (session_id, *(sample[c] for c in SAMPLE_COLS)))

    def finish_session(self, session_id: int, status: str, totals: dict,
                       packet_rows: list[tuple], statistics: dict) -> None:
        """One transaction: totals + status, every packet row, and the statistics rows."""
        with self.conn:
            self.conn.execute(
                "UPDATE test_sessions SET ended_at=?, status=?, packets_sent=?, packets_received=?,"
                " server_received=?, duplicates=?, out_of_order=? WHERE id=?",
                (_now(), status, totals["sent"], totals["received"], totals.get("server_received"),
                 totals["duplicates"], totals["out_of_order"], session_id))
            self.conn.executemany(
                "INSERT OR REPLACE INTO packets (session_id, seq, send_us, recv_us, rtt_us, status)"
                " VALUES (?,?,?,?,?,?)",
                [(session_id, *row) for row in packet_rows])
            for metric, s in statistics.items():
                if s is None:
                    continue
                self.conn.execute(
                    f"INSERT OR REPLACE INTO statistics (session_id, metric, {', '.join(STAT_COLS)})"
                    f" VALUES (?, ?{', ?' * len(STAT_COLS)})",
                    (session_id, metric, *(s[c] for c in STAT_COLS)))

    def mark_interrupted(self) -> int:
        """Sessions still 'running' at start-up were cut off by a crash: mark them failed."""
        with self.conn:
            cur = self.conn.execute("UPDATE test_sessions SET status='failed' WHERE status='running'")
        return cur.rowcount

    def delete_session(self, session_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM test_sessions WHERE id=?", (session_id,))
        return cur.rowcount > 0

    # ------------------------------------------------------------------- reads
    def list_sessions(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT s.*, st.mean AS rtt_mean_ms, st.p95 AS rtt_p95_ms FROM test_sessions s"
            " LEFT JOIN statistics st ON st.session_id = s.id AND st.metric = 'rtt_ms'"
            " ORDER BY s.id DESC").fetchall()
        return [dict(r) for r in rows]

    def load_session(self, session_id: int) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM test_sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            return None
        samples = self.conn.execute(
            "SELECT * FROM samples WHERE session_id=? ORDER BY t_s", (session_id,)).fetchall()
        stats = self.conn.execute(
            "SELECT * FROM statistics WHERE session_id=? ORDER BY id", (session_id,)).fetchall()
        return {
            "session": dict(row),
            "samples": [dict(r) for r in samples],
            "statistics": {r["metric"]: dict(r) for r in stats},
        }

    def load_packets(self, session_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT seq, send_us, recv_us, rtt_us, status FROM packets WHERE session_id=? ORDER BY seq",
            (session_id,)).fetchall()
        return [dict(r) for r in rows]
