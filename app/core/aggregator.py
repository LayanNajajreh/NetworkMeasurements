"""Builds 1-second samples and the end-of-test summary from client events.

Binning rules (all times are the client's, relative to the start of the DATA phase):
  * sent, lost, loss %, mean RTT and jitter -> by the packet's SEND second
  * received, bytes, throughput, pps_rx     -> by the echo's RECEIVE second

A send-second is only complete once every packet sent in it has either echoed or timed
out, so sample s is closed at tick s + 1 + ceil(timeout). With the default 1 s timeout
the charts therefore trail real time by 2 seconds, but every sample is final when drawn.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Optional

from .statistics import summarize

US = 1_000_000


@dataclass
class Sample:
    t_s: int
    sent: int
    received: int
    lost: int
    bytes_rx: int
    throughput_kbps: float
    rtt_avg_ms: Optional[float]
    jitter_ms: Optional[float]
    pps_tx: float
    pps_rx: float

    @property
    def loss_pct(self) -> float:
        return 100.0 * self.lost / self.sent if self.sent else 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class Aggregator:
    def __init__(self, duration_s: int, timeout_ms: int = 1000):
        self.duration_s = duration_s
        self.timeout_ms = timeout_ms
        self.packets: dict[int, dict] = {}        # seq -> send_us, recv_us, rtt_us, status
        self._send_bins: dict[int, list[int]] = defaultdict(list)
        self._recv_bins: dict[int, list[int]] = defaultdict(lambda: [0, 0])   # [count, bytes]
        self._next_close = 0
        self.samples: list[Sample] = []
        # live counters
        self.sent = 0
        self.received = 0
        self.lost_events = 0
        self.duplicates = 0
        self.out_of_order = 0
        self.late = 0
        self.bytes_rx = 0
        self.last_rtt_ms: Optional[float] = None
        self.elapsed_s = 0
        # control events
        self.probe: Optional[dict] = None
        self.start: Optional[dict] = None
        self.report: Optional[dict] = None
        self.done: Optional[dict] = None
        self.errors: list[str] = []

    @property
    def _lag(self) -> int:
        return 1 + math.ceil(self.timeout_ms / 1000)

    # ------------------------------------------------------------------ events
    def feed(self, ev: dict) -> list[Sample]:
        """Process one event. Returns the samples it closed (usually none or one)."""
        kind = ev["ev"]
        if kind == "pkt":
            seq = ev["seq"]
            self.packets[seq] = {
                "send_us": ev["send_us"], "recv_us": ev["recv_us"], "rtt_us": ev["rtt_us"],
                "status": "ooo" if ev["flag"] == "ooo" else "ok",
            }
            self._send_bins[ev["send_us"] // US].append(seq)
            rb = self._recv_bins[ev["recv_us"] // US]
            rb[0] += 1
            rb[1] += ev["bytes"]
            self.received += 1
            self.bytes_rx += ev["bytes"]
            self.last_rtt_ms = ev["rtt_us"] / 1000
            if ev["flag"] == "ooo":
                self.out_of_order += 1
        elif kind == "lost":
            seq = ev["seq"]
            self.packets[seq] = {"send_us": ev["send_us"], "recv_us": None, "rtt_us": None, "status": "lost"}
            self._send_bins[ev["send_us"] // US].append(seq)
            self.lost_events += 1
        elif kind == "dup":
            self.duplicates += 1
        elif kind == "late":
            self.late += 1
        elif kind == "tick":
            self.elapsed_s = ev["t"]
            self.sent = max(self.sent, ev["sent"])
            return self._close_until(ev["t"] - self._lag)
        elif kind == "start":
            self.start = ev
            self.duration_s = ev["duration"]
            self.timeout_ms = ev.get("timeout_ms", self.timeout_ms)
        elif kind == "probe":
            self.probe = ev
        elif kind == "report":
            self.report = ev
        elif kind == "done":
            self.done = ev
            self.sent = max(self.sent, ev["sent"])
            return self.finish()
        elif kind == "error":
            self.errors.append(ev["msg"])
        return []

    def finish(self) -> list[Sample]:
        """Close every remaining second (end of test, or the client was stopped/killed)."""
        keys = list(self._send_bins) + list(self._recv_bins)
        return self._close_until(max(keys, default=-1))

    # ----------------------------------------------------------------- samples
    def _close_until(self, last_s: int) -> list[Sample]:
        out = []
        while self._next_close <= last_s:
            out.append(self._build(self._next_close))
            self._next_close += 1
        self.samples.extend(out)
        return out

    def _build(self, s: int) -> Sample:
        seqs = self._send_bins.pop(s, [])
        rx_count, rx_bytes = self._recv_bins.pop(s, (0, 0))
        rtts, diffs = [], []
        lost = 0
        for q in seqs:
            p = self.packets[q]
            if p["rtt_us"] is None:
                lost += 1
                continue
            rtts.append(p["rtt_us"])
            prev = self.packets.get(q - 1)
            if prev is not None and prev["rtt_us"] is not None:
                diffs.append(abs(p["rtt_us"] - prev["rtt_us"]))
        return Sample(
            t_s=s,
            sent=len(seqs),
            received=rx_count,
            lost=lost,
            bytes_rx=rx_bytes,
            throughput_kbps=rx_bytes * 8 / 1000,
            rtt_avg_ms=(sum(rtts) / len(rtts) / 1000) if rtts else None,
            jitter_ms=(sum(diffs) / len(diffs) / 1000) if diffs else None,
            pps_tx=float(len(seqs)),
            pps_rx=float(rx_count),
        )

    # ----------------------------------------------------------------- summary
    def jitter_diffs_ms(self) -> list[float]:
        """|RTT_i - RTT_(i-1)| for consecutive seqs that were both received."""
        out = []
        for seq in sorted(self.packets):
            p, prev = self.packets[seq], self.packets.get(seq - 1)
            if prev is not None and p["rtt_us"] is not None and prev["rtt_us"] is not None:
                out.append(abs(p["rtt_us"] - prev["rtt_us"]) / 1000)
        return out

    def inter_arrival_ms(self) -> list[float]:
        arrivals = sorted(p["recv_us"] for p in self.packets.values() if p["recv_us"] is not None)
        return [(b - a) / 1000 for a, b in zip(arrivals, arrivals[1:])]

    def summary(self, resolved_only: bool = False) -> dict:
        rtt_ms = [p["rtt_us"] / 1000 for p in self.packets.values() if p["rtt_us"] is not None]
        # Only whole seconds inside the test duration; drain seconds carry partial data.
        full = [s for s in self.samples if s.t_s < self.duration_s]
        stats = {
            "rtt_ms": summarize(rtt_ms),
            "jitter_ms": summarize(self.jitter_diffs_ms(), ("max", "mean", "p95")),
            "throughput_kbps": summarize([s.throughput_kbps for s in full], ("min", "max", "mean", "median")),
            "pps_rx": summarize([s.pps_rx for s in full], ("min", "max", "mean")),
            "iat_ms": summarize(self.inter_arrival_ms(), ("mean", "stddev", "p95")),
        }
        # resolved_only: the client was killed, so packets still in flight have no outcome;
        # counting them as lost would invent loss that never happened.
        sent = len(self.packets) if resolved_only else max(self.sent, len(self.packets))
        received = self.received
        totals = {
            "sent": sent,
            "received": received,
            "lost": sent - received,
            "loss_pct": 100.0 * (sent - received) / sent if sent else 0.0,
            "duplicates": self.duplicates,
            "out_of_order": self.out_of_order,
            "late": self.late,
            "bytes_tx": (self.done or {}).get("bytes_tx", sent * ((self.start or {}).get("size", 0))),
            "bytes_rx": self.bytes_rx,
            "server_received": None,
            "upstream_lost": None,
            "downstream_lost": None,
        }
        if self.report and self.report.get("available"):
            srv = self.report["server_rx"]
            totals["server_received"] = srv
            totals["upstream_lost"] = sent - srv
            totals["downstream_lost"] = srv - received
        return {"statistics": stats, "totals": totals}

    def packet_rows(self) -> list[tuple]:
        return [(seq, p["send_us"], p["recv_us"], p["rtt_us"], p["status"])
                for seq, p in sorted(self.packets.items())]
