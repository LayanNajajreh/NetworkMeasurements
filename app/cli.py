"""NetMetrics command line: run tests and inspect saved sessions without the GUI.

    python -m app.cli probe   [--server IP]
    python -m app.cli run     [--server IP] [--duration 30] [--size 512] [--rate 100] [--note TEXT]
    python -m app.cli run     --fake --fake-args "--loss 0.05 --delay-ms 20"     (no C client needed)
    python -m app.cli list
    python -m app.cli show    ID
    python -m app.cli export  ID [--out exports]
    python -m app.cli delete  ID
"""
from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path

from .config import MODES, ROOT, load_settings
from .core.export import export_session
from .core.runner import TestConfig, probe, run_test
from .db.database import Database

FAKE_CLIENT = ROOT / "tools" / "fake_client.py"
METRIC_LABELS = {
    "rtt_ms": "RTT (ms)", "jitter_ms": "Jitter |dRTT| (ms)", "throughput_kbps": "Throughput (kbit/s)",
    "pps_rx": "Packet rate rx (pps)", "iat_ms": "Inter-arrival (ms)",
}


def _fmt(v, digits=3) -> str:
    return "-" if v is None else f"{v:.{digits}f}"


def print_statistics(stats: dict) -> None:
    print(f"\n{'Metric':<22}{'n':>7}{'Min':>10}{'Max':>10}{'Mean':>10}{'Median':>10}{'StdDev':>10}{'P95':>10}")
    for metric, label in METRIC_LABELS.items():
        s = stats.get(metric)
        if not s:
            continue
        print(f"{label:<22}{s['n']:>7}" + "".join(
            f"{_fmt(s[k]):>10}" for k in ("min", "max", "mean", "median", "stddev", "p95")))


def print_totals(sent, received, server_rx, dup, ooo) -> None:
    lost = sent - received
    pct = 100 * lost / sent if sent else 0
    line = f"\nLoss: {lost} of {sent} ({pct:.2f}%)"
    if server_rx is not None:
        line += f"  | upstream {sent - server_rx}, downstream {server_rx - received}"
    else:
        line += "  | direction split unavailable (no REPORT)"
    print(line)
    print(f"Order: {dup} duplicates, {ooo} out-of-order")


def _config_from_args(args, settings) -> TestConfig:
    preset = MODES[args.mode]
    cfg = TestConfig(
        server_ip=args.server or settings["server_ip"],
        server_port=args.port or settings["server_port"],
        duration_s=args.duration,
        packet_size=args.size or preset.get("packet_size", 512),
        rate_pps=args.rate or preset.get("rate_pps", 100),
        mode=args.mode,
        note=args.note,
        timeout_ms=settings["timeout_ms"],
    )
    if getattr(args, "fake", False):
        cfg.extra_args = shlex.split(args.fake_args or "")
    return cfg


def _client(args, settings) -> Path:
    if getattr(args, "fake", False):
        return FAKE_CLIENT
    return Path(args.client) if args.client else settings["client_path"]


def cmd_probe(args, settings, db) -> int:
    cfg = _config_from_args(args, settings)
    ev = probe(_client(args, settings), cfg)
    if ev.get("ok"):
        print(f"Server {cfg.server_ip}:{cfg.server_port} reachable, probe RTT {ev['rtt_us'] / 1000:.3f} ms")
        return 0
    print(f"Server {cfg.server_ip}:{cfg.server_port} NOT reachable (no PROBE_ACK)")
    return 2


def cmd_run(args, settings, db) -> int:
    cfg = _config_from_args(args, settings)
    client = _client(args, settings)
    print(f"Test: {cfg.server_ip}:{cfg.server_port}  {cfg.duration_s} s  {cfg.packet_size} B  "
          f"{cfg.rate_pps} pps  offered load {cfg.offered_kbps:.1f} kbit/s  ({client.name})")
    print("Samples trail real time by ~2 s (each second is closed once its losses are known).")
    print(f"{'t':>4} {'sent':>6} {'rx':>6} {'lost':>5} {'loss%':>6} {'RTT ms':>8} {'jit ms':>8} {'kbit/s':>9}")

    def on_sample(s, agg):
        print(f"{s.t_s:>4} {s.sent:>6} {s.received:>6} {s.lost:>5} {s.loss_pct:>6.2f} "
              f"{_fmt(s.rtt_avg_ms):>8} {_fmt(s.jitter_ms):>8} {s.throughput_kbps:>9.1f}", flush=True)

    try:
        res = run_test(db, cfg, client, on_sample=on_sample)
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    t = res.summary["totals"]
    print(f"\nSession #{res.session_id}: {res.status}")
    for e in res.errors:
        print(f"  ! {e}")
    print_statistics(res.summary["statistics"])
    print_totals(t["sent"], t["received"], t["server_received"], t["duplicates"], t["out_of_order"])
    if t["late"]:
        print(f"Late echoes (after the timeout, counted as lost): {t['late']}")
    return 0 if res.status in ("completed", "stopped") else 1


def cmd_list(args, settings, db) -> int:
    rows = db.list_sessions()
    if not rows:
        print("No sessions yet.")
        return 0
    print(f"{'#':>4}  {'started':<19}  {'settings':<24} {'status':<10} {'RTT mean':>9} {'loss':>7}  note")
    for r in rows:
        sent, rx = r["packets_sent"] or 0, r["packets_received"] or 0
        loss = f"{100 * (sent - rx) / sent:.2f}%" if sent else "-"
        rtt = f"{r['rtt_mean_ms']:.3f}" if r["rtt_mean_ms"] is not None else "-"
        settings_txt = f"{r['duration_s']}s {r['rate_pps']}pps {r['packet_size']}B"
        print(f"{r['id']:>4}  {r['started_at']:<19}  {settings_txt:<24} {r['status']:<10} {rtt:>9} {loss:>7}  {r['note'] or ''}")
    return 0


def cmd_show(args, settings, db) -> int:
    data = db.load_session(args.id)
    if data is None:
        print(f"No session {args.id}")
        return 1
    s = data["session"]
    print(f"Session #{s['id']}  {s['status']}  started {s['started_at']}  ended {s['ended_at'] or '-'}")
    print(f"Server {s['server_ip']}:{s['server_port']}  mode {s['mode']}  {s['duration_s']} s  "
          f"{s['packet_size']} B  {s['rate_pps']} pps  note: {s['note'] or '-'}")
    print_statistics(data["statistics"])
    print_totals(s["packets_sent"], s["packets_received"], s["server_received"], s["duplicates"], s["out_of_order"])
    print(f"{len(data['samples'])} per-second samples stored")
    return 0


def cmd_export(args, settings, db) -> int:
    try:
        paths = export_session(db, args.id, Path(args.out))
    except KeyError as exc:
        print(exc)
        return 1
    for p in paths:
        print(f"wrote {p}")
    return 0


def cmd_delete(args, settings, db) -> int:
    ok = db.delete_session(args.id)
    print(f"Session {args.id} deleted" if ok else f"No session {args.id}")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="NetMetrics command line")
    p.add_argument("--db", help="SQLite file (default from config/settings.json)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def test_opts(sp, full=True):
        sp.add_argument("--server", help="server IP (default from settings)")
        sp.add_argument("--port", type=int)
        sp.add_argument("--client", help="path to client.exe (default from settings)")
        sp.add_argument("--fake", action="store_true", help="use tools/fake_client.py instead of the C client")
        sp.add_argument("--fake-args", default="", help='options for the fake client, e.g. "--loss 0.05"')
        sp.add_argument("--mode", choices=list(MODES), default="custom")
        if full:
            sp.add_argument("--duration", type=int, default=10)
            sp.add_argument("--size", type=int)
            sp.add_argument("--rate", type=int)
            sp.add_argument("--note", default="")
        else:
            sp.set_defaults(duration=10, size=None, rate=None, note="")

    test_opts(sub.add_parser("probe", help="check that the server answers"), full=False)
    test_opts(sub.add_parser("run", help="run a test and save it"))
    sub.add_parser("list", help="list saved sessions")
    for name in ("show", "delete"):
        sp = sub.add_parser(name)
        sp.add_argument("id", type=int)
    sp = sub.add_parser("export", help="write CSV files for one session")
    sp.add_argument("id", type=int)
    sp.add_argument("--out", default=str(ROOT / "exports"))
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_settings()
    db = Database(args.db or settings["db_path"])
    db.mark_interrupted()
    try:
        return {"probe": cmd_probe, "run": cmd_run, "list": cmd_list, "show": cmd_show,
                "export": cmd_export, "delete": cmd_delete}[args.cmd](args, settings, db)
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
