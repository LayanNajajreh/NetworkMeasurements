# Test log (Phase 9)

Fill in one block per run, with **real measured numbers only**. Use `python -m app.cli show ID`
for the values, and keep the Wireshark capture in `docs/captures/`.

| # | Scenario | netem command (VM) | Settings | RTT mean / P95 (ms) | Loss % (up / down) | Throughput mean (kbit/s) | Jitter (ms) | OOO | Wireshark req / echo | Session ID |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Normal | none | 30 s · 100 pps · 512 B | | | | | | | |
| 2a | Delay | `delay 50ms` | 30 s · 100 pps · 512 B | | | | | | | |
| 2b | Delay + jitter | `delay 50ms 10ms` | 30 s · 100 pps · 512 B | | | | | | | |
| 3 | Loss | `loss 5%` | 60 s · 100 pps · 512 B | | | | | | | |
| 4 | Rate limit | `rate 5mbit` | 15 s · 100…2000 pps · 1400 B | | | | | | | |
| 5 | Packet sizes | none | 20 s · 100 pps · 64…1472 B | | | | | | | |
| 6 | Durations | `loss 5%` | 10/30/60 s · 100 pps · 512 B | | | | | | | |

## Notes and differences from references

- 
