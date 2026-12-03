"""One measurement session, independent of how the client process is run.

Both the CLI (subprocess) and the GUI (QProcess) use it:
    s = TestSession(db, cfg, client)       # validates, inserts the 'running' row
    cmd = s.command                         # argv for the client
    ev, samples = s.feed_line(line)         # per stdout line
    result = s.finish(exit_code, stopped)   # totals, packets, statistics -> SQLite
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..config import LIMITS
from ..db.database import Database
from .aggregator import Aggregator, Sample
from .event_parser import ParseError, parse_line

EXIT_MEANING = {0: "ok", 1: "runtime error", 2: "server unreachable", 3: "bad arguments"}


@dataclass
class TestConfig:
    __test__ = False   # not a pytest test class
    server_ip: str
    server_port: int = 5005
    duration_s: int = 10
    packet_size: int = 512
    rate_pps: int = 100
    mode: str = "custom"
    note: str = ""
    timeout_ms: int = 1000
    extra_args: list[str] = field(default_factory=list)   # e.g. options for the fake client

    @property
    def offered_kbps(self) -> float:
        return self.rate_pps * self.packet_size * 8 / 1000


def validate(cfg: TestConfig) -> list[str]:
    errors = []
    for name, (lo, hi) in LIMITS.items():
        value = getattr(cfg, name)
        if not lo <= value <= hi:
            errors.append(f"{name} must be between {lo} and {hi} (got {value})")
    if not 1 <= cfg.server_port <= 65535:
        errors.append("server_port must be between 1 and 65535")
    if not cfg.server_ip.strip():
        errors.append("server_ip is required")
    return errors


def build_command(client: Path, cfg: TestConfig, test_id: int, probe_only: bool = False) -> list[str]:
    prefix = [sys.executable, str(client)] if client.suffix == ".py" else [str(client)]
    args = ["--server", cfg.server_ip, "--port", str(cfg.server_port), "--test-id", str(test_id)]
    if probe_only:
        args.append("--probe-only")
    else:
        args += ["--duration", str(cfg.duration_s), "--size", str(cfg.packet_size),
                 "--rate", str(cfg.rate_pps), "--timeout-ms", str(cfg.timeout_ms)]
    return prefix + args + list(cfg.extra_args)


@dataclass
class RunResult:
    session_id: int
    status: str
    exit_code: Optional[int]
    summary: dict
    errors: list[str]


class TestSession:
    __test__ = False   # not a pytest test class

    def __init__(self, db: Database, cfg: TestConfig, client: Path):
        problems = validate(cfg)
        if problems:
            raise ValueError("; ".join(problems))
        if not client.exists():
            raise FileNotFoundError(f"client executable not found: {client}")
        self.db, self.cfg, self.client = db, cfg, client
        self.session_id = db.create_session(cfg.server_ip, cfg.server_port, cfg.mode, cfg.duration_s,
                                            cfg.packet_size, cfg.rate_pps, cfg.note)
        self.agg = Aggregator(cfg.duration_s, cfg.timeout_ms)
        self.result: Optional[RunResult] = None

    @property
    def command(self) -> list[str]:
        return build_command(self.client, self.cfg, self.session_id)

    def _store(self, samples: list[Sample]) -> list[Sample]:
        for s in samples:
            self.db.add_sample(self.session_id, s.to_dict())
        return samples

    def feed_line(self, line: str) -> tuple[Optional[dict], list[Sample]]:
        try:
            ev = parse_line(line)
        except ParseError:
            return None, []          # ignore anything that is not a valid event line
        return ev, self._store(self.agg.feed(ev))

    def finish(self, exit_code: Optional[int], stopped: bool = False) -> RunResult:
        """Close the remaining seconds and save totals, packets and statistics in one transaction."""
        if self.result:
            return self.result
        agg = self.agg
        self._store(agg.finish())
        if stopped or (agg.done and agg.done.get("stopped")):
            status = "stopped"
        elif exit_code == 0 and agg.done:
            status = "completed"
        else:
            status = "failed"
            if exit_code not in (0, None):
                agg.errors.append(f"client exited with code {exit_code} ({EXIT_MEANING.get(exit_code, 'unknown')})")
        # A killed client never reports its in-flight packets: count only resolved ones as sent.
        summary = agg.summary(resolved_only=(status == "stopped" and agg.done is None))
        self.db.finish_session(self.session_id, status, summary["totals"], agg.packet_rows(), summary["statistics"])
        self.result = RunResult(self.session_id, status, exit_code, summary, agg.errors)
        return self.result
