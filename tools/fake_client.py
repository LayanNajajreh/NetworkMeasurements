"""Fake NetMetrics client: prints the same JSON event lines as c/build/client.exe, but from a
simulated network. Use it to develop and test the Python side (and the GUI) before the C
client and the VM are ready. It never touches the network.

    python tools/fake_client.py --server x --duration 10 --rate 100 --size 512 --test-id 1 \
        [--loss 0.05] [--delay-ms 0.5] [--jitter-ms 0.2] [--fast] [--seed 1]

Loss is applied on the server->client path only (like netem on the VM's egress), so the
REPORT shows server_rx = sent. Times are simulated; --fast prints everything at once.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time

US = 1_000_000


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--server", required=True)
    p.add_argument("--port", type=int, default=5005)
    p.add_argument("--duration", type=int, default=10)
    p.add_argument("--size", type=int, default=512)
    p.add_argument("--rate", type=int, default=100)
    p.add_argument("--test-id", type=int, default=0)
    p.add_argument("--timeout-ms", type=int, default=1000)
    p.add_argument("--probe-only", action="store_true")
    p.add_argument("--loss", type=float, default=0.0, help="downstream loss probability 0..1")
    p.add_argument("--delay-ms", type=float, default=0.5, help="base RTT")
    p.add_argument("--jitter-ms", type=float, default=0.15, help="uniform +/- RTT variation")
    p.add_argument("--fast", action="store_true", help="do not wait in real time")
    p.add_argument("--seed", type=int, default=None)
    a = p.parse_args(argv)
    rnd = random.Random(a.seed)

    def out(obj):
        sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    out({"ev": "probe", "ok": True, "rtt_us": int(a.delay_ms * 1000)})
    if a.probe_only:
        return 0

    total = a.rate * a.duration
    timeout_us = a.timeout_ms * 1000
    out({"ev": "start", "test_id": a.test_id, "rate": a.rate, "size": a.size,
         "duration": a.duration, "timeout_ms": a.timeout_ms, "packets": total})

    # Build (time_us, order, event) for every packet, then emit in time order.
    events = []
    received = []
    for seq in range(total):
        send = seq * US // a.rate
        if rnd.random() < a.loss:
            events.append((send + timeout_us, 0, {"ev": "lost", "seq": seq, "send_us": send}))
            continue
        rtt = max(50, int((a.delay_ms + rnd.uniform(-a.jitter_ms, a.jitter_ms)) * 1000))
        received.append((send + rtt, seq, send, rtt))
    received.sort()
    highest = -1
    for recv, seq, send, rtt in received:
        flag = "ooo" if seq < highest else "ok"
        highest = max(highest, seq)
        events.append((recv, 0, {"ev": "pkt", "seq": seq, "send_us": send, "recv_us": recv,
                                 "rtt_us": rtt, "bytes": a.size, "flag": flag}))
    end = max((t for t, _, _ in events), default=0)
    sent_by = lambda t: min(total, (t * a.rate + US - 1) // US)   # packets due before t
    prev = 0
    for k in range(1, end // US + 2):
        sent = sent_by(k * US)
        events.append((k * US, 1, {"ev": "tick", "t": k, "sent": sent, "pps_tx": sent - prev}))
        prev = sent
    events.sort(key=lambda e: (e[0], e[1]))

    start = time.perf_counter()
    for t_us, _, ev in events:
        if ev["ev"] == "tick" and t_us > end + US:
            break
        if not a.fast:
            wait = t_us / US - (time.perf_counter() - start)
            if wait > 0:
                time.sleep(wait)
        out(ev)

    n_rx = len(received)
    out({"ev": "report", "available": True, "server_rx": total, "server_dup": 0, "server_ooo": 0})
    out({"ev": "done", "sent": total, "received": n_rx, "lost": total - n_rx, "duplicates": 0,
         "out_of_order": sum(1 for _, _, e in events if e.get("flag") == "ooo"), "late": 0,
         "bytes_tx": total * a.size, "bytes_rx": n_rx * a.size, "elapsed_us": end, "stopped": False})
    return 0


if __name__ == "__main__":
    sys.exit(main())
