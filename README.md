# NetMetrics: UDP network measurements

Computer Networks course project (Al-Quds University).

A **C client** on Windows sends numbered, timestamped UDP packets to a **C echo server** in an
Ubuntu VM. Each echo gives one RTT sample, and the sequence numbers show loss, duplicates and
reordering. A **Python** layer turns the client's per-packet events into 1-second samples and
statistics, and stores every session in **SQLite**. **Wireshark** and **tc/netem** are used to
validate the numbers.

Install everything first: see **[INSTALL.md](INSTALL.md)**.

## Measurements

| Measurement | How it is computed |
|---|---|
| RTT | `t_recv − t_send`, both read from the client's monotonic clock |
| Packet loss | no echo within 1 s → lost. The server REPORT splits it into upstream and downstream |
| Throughput | bytes of unique echoes received per second × 8 |
| Packet rate | packets sent and echoes received per second |
| Jitter | mean of \|RTT_i − RTT_(i−1)\| over consecutive received seqs |
| Inter-arrival time | gap between consecutive echo arrivals |
| Duplicates / out-of-order | seq seen twice / seq lower than the highest received |

Statistics: min, max, mean, median, sample std dev and P95 (nearest rank), applied only where
they are meaningful (see `app/core/aggregator.py → summary()`).

## Quick start

Desktop app (Dashboard, New Test, Live, Statistics, History):

```powershell
cd C:\projects_final\NetworkMeasurments
.\.venv\Scripts\python.exe -m app.main
```

Command line:

```powershell
# 1. Build the C programs (needs MinGW-w64, see INSTALL.md)
mingw32-make -C c
.\c\build\test_protocol.exe

# 2a. Everything on one machine: server on loopback
.\c\build\netmetrics_server.exe --port 5005
# (second terminal)
python -m app.cli run --server 127.0.0.1 --duration 10 --rate 100 --size 512 --note "loopback"

# 2b. The real lab: server in the VM
python -m app.cli probe
python -m app.cli run --duration 30 --note "baseline, no netem"

# 3. Inspect and export
python -m app.cli list
python -m app.cli show 1
python -m app.cli export 1          # CSV files in exports/
```

No compiler or VM yet? `--fake` uses `tools/fake_client.py`, which prints the same event lines
from a simulated network:

```powershell
python -m app.cli run --fake --fake-args "--loss 0.05 --delay-ms 20 --jitter-ms 5" --duration 10
```

## Tests

```powershell
python -m unittest discover -s tests -t . -v      # Python: statistics, parser, aggregator, DB, pipeline
mingw32-make -C c test                            # C: protocol encode/decode
```

## Layout

```
c/common/      protocol.h/.c (24-byte header), net_compat.h (Winsock/POSIX), timeutil (µs clock)
c/client/      client.c  → build/client.exe       measuring program, prints JSON event lines
c/server/      server.c  → build/netmetrics_server echo server (Linux VM, or Windows for loopback)
c/tests/       test_protocol.c
app/core/      event_parser, aggregator (1 s samples), statistics, runner, export
app/db/        schema.sql, database.py (4 tables)
app/cli.py     command line front end
app/ui/        PySide6 GUI (Phase 7)
app/charts/    PyQtGraph live charts (Phase 7)
config/        settings.json (server IP, port, client path, DB path)
scripts/       netem_apply.sh / netem_clear.sh (run in the VM)
tools/         fake_client.py
tests/         Python tests
docs/          protocol.md, test-log.md, screenshots/, captures/
```

## Roadmap status

| Phase | Status |
|---|---|
| 1–2 Socket basics, environment | Environment: install MinGW-w64, create Ubuntu VM (INSTALL.md) |
| 3–4 UDP client/server, measurements | ✅ built (gcc 16.2 on Windows, gcc in the VM); tested on loopback and Windows → VM (192.168.56.10) |
| 5 Statistics | ✅ tested |
| 6 Database | ✅ tested |
| 7 GUI | ✅ five screens (PySide6 + PyQtGraph), offscreen smoke tests |
| 8 GUI ↔ C integration | ✅ QProcess runner; tested against the VM |
| 9 netem + Wireshark validation | `scripts/`, `docs/test-log.md` |
| 10 Demo | — |
