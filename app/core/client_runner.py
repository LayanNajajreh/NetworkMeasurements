"""QProcess wrapper: runs the C client (or the fake client) without blocking the GUI.

Signals carry parsed events, closed 1-second samples and the final RunResult. Stop uses
QProcess.kill(): the partial session is saved as 'stopped', counting only packets whose
outcome is known."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QProcess, Signal

from ..db.database import Database
from .event_parser import ParseError, parse_line
from .session import RunResult, TestConfig, TestSession, build_command


def _program_and_args(cmd: list[str]) -> tuple[str, list[str]]:
    return cmd[0], cmd[1:]


class ClientRunner(QObject):
    started = Signal(int)            # session id
    event = Signal(dict)             # every valid event line
    sample = Signal(object)          # aggregator.Sample
    finished = Signal(object)        # session.RunResult
    failed_to_start = Signal(str)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.session: Optional[TestSession] = None
        self._proc: Optional[QProcess] = None
        self._buf = b""
        self._stop_requested = False

    @property
    def running(self) -> bool:
        return self._proc is not None

    def start(self, db: Database, cfg: TestConfig, client: Path) -> int:
        """Validate, insert the session row and start the client. Raises ValueError/FileNotFoundError."""
        if self.running:
            raise RuntimeError("a test is already running")
        self.session = TestSession(db, cfg, client)
        self._buf = b""
        self._stop_requested = False
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._on_stdout)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        self._proc = proc
        program, args = _program_and_args(self.session.command)
        proc.start(program, args)
        self.started.emit(self.session.session_id)
        return self.session.session_id

    def stop(self) -> None:
        if self._proc is not None:
            self._stop_requested = True
            self._proc.kill()

    # ----------------------------------------------------------------- slots
    def _on_stdout(self) -> None:
        self._buf += bytes(self._proc.readAllStandardOutput())
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            self._handle(raw.decode("utf-8", errors="replace"))

    def _handle(self, line: str) -> None:
        ev, samples = self.session.feed_line(line)
        for s in samples:
            self.sample.emit(s)
        if ev is not None:
            self.event.emit(ev)

    def _on_finished(self, exit_code: int, exit_status) -> None:
        if self._proc is None:
            return
        self._on_stdout()
        if self._buf.strip():
            self._handle(self._buf.decode("utf-8", errors="replace"))
        crashed = exit_status == QProcess.ExitStatus.CrashExit
        self._complete(None if crashed else exit_code, stopped=self._stop_requested)

    def _on_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart and self._proc is not None:
            msg = f"could not start the client: {self._proc.errorString()}"
            self.session.agg.errors.append(msg)
            self.failed_to_start.emit(msg)
            self._complete(None, stopped=False)

    def _complete(self, exit_code, stopped: bool) -> None:
        proc, self._proc = self._proc, None
        before = len(self.session.agg.samples)
        result: RunResult = self.session.finish(exit_code, stopped=stopped)
        for s in self.session.agg.samples[before:]:
            self.sample.emit(s)
        if proc is not None:
            proc.deleteLater()
        self.finished.emit(result)


class ProbeRunner(QObject):
    """Runs `client --probe-only` asynchronously. result(ok, rtt_ms or None, message)."""
    result = Signal(bool, object, str)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._proc: Optional[QProcess] = None

    def probe(self, cfg: TestConfig, client: Path) -> None:
        if self._proc is not None:
            return
        if not client.exists():
            self.result.emit(False, None, f"client not found: {client}")
            return
        proc = QProcess(self)
        self._proc = proc
        proc.finished.connect(self._done)
        proc.errorOccurred.connect(lambda _e: self._done(-1, None))
        program, args = _program_and_args(build_command(client, cfg, 0, probe_only=True))
        proc.start(program, args)

    def _done(self, _code, _status) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        out = bytes(proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        proc.deleteLater()
        for line in out.splitlines():
            try:
                ev = parse_line(line)
            except ParseError:
                continue
            if ev["ev"] == "probe":
                if ev["ok"]:
                    rtt = ev.get("rtt_us", 0) / 1000
                    self.result.emit(True, rtt, f"Server reachable · probe RTT {rtt:.2f} ms")
                    return
                break
        self.result.emit(False, None, "Server not reachable (no PROBE_ACK)")
