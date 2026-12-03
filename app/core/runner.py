"""Headless test runner for the CLI: runs the client with subprocess and feeds a TestSession.
The GUI does the same with QProcess (app/core/client_runner.py)."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable, Optional

from ..db.database import Database
from .aggregator import Aggregator, Sample
from .event_parser import ParseError, parse_line
from .session import EXIT_MEANING, RunResult, TestConfig, TestSession, build_command, validate

__all__ = ["EXIT_MEANING", "RunResult", "TestConfig", "build_command", "probe", "run_test", "validate"]


def probe(client: Path, cfg: TestConfig) -> dict:
    """Run the client in --probe-only mode. Returns the probe event (ok, rtt_us)."""
    if not client.exists():
        raise FileNotFoundError(f"client executable not found: {client}")
    out = subprocess.run(build_command(client, cfg, 0, probe_only=True),
                         capture_output=True, text=True, timeout=10)
    for line in out.stdout.splitlines():
        try:
            ev = parse_line(line)
        except ParseError:
            continue
        if ev["ev"] == "probe":
            return ev
    return {"ev": "probe", "ok": False}


def run_test(db: Database, cfg: TestConfig, client: Path,
             on_sample: Optional[Callable[[Sample, Aggregator], None]] = None,
             on_event: Optional[Callable[[dict, Aggregator], None]] = None) -> RunResult:
    session = TestSession(db, cfg, client)

    def pump(stream) -> None:
        for line in stream:
            ev, samples = session.feed_line(line)
            for s in samples:
                if on_sample:
                    on_sample(s, session.agg)
            if ev and on_event:
                on_event(ev, session.agg)

    proc = subprocess.Popen(session.command, stdout=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    interrupted = False
    try:
        pump(proc.stdout)
    except KeyboardInterrupt:
        # Ctrl+C reaches the client too; it stops sending, drains for 1 s and reports.
        interrupted = True
        try:
            pump(proc.stdout)
        except KeyboardInterrupt:
            proc.kill()
    try:
        rc = proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        rc = proc.wait()
    proc.stdout.close()

    before = len(session.agg.samples)
    result = session.finish(rc, stopped=interrupted)
    for s in session.agg.samples[before:]:
        if on_sample:
            on_sample(s, session.agg)
    return result
