# NetMetrics protocol

UDP, port 5005. Every packet starts with a 24-byte header in network byte order:

| Bytes | Field | Size | Meaning |
|---|---|---|---|
| 0–1 | magic | 2 | `0x4E4D` ("NM") |
| 2 | version | 1 | 1 |
| 3 | type | 1 | PROBE=1, START=2, DATA=3, END=4; replies set bit `0x80` |
| 4–7 | test_id | 4 | session id from SQLite |
| 8–11 | seq | 4 | 0, 1, 2 … per test |
| 12–19 | send_ts_us | 8 | client monotonic clock, µs (the server copies it back) |
| 20–21 | payload_len | 2 | bytes after the header (must equal datagram length − 24) |
| 22–23 | reserved | 2 | 0 |
| 24… | payload | 0–1448 | filler up to the packet size (64–1472 B). REPORT: server_rx, server_dup, server_ooo (3 × uint32) |

Example: DATA, test 17, seq 42, ts 100 000 000 µs, 512 bytes:
`4E 4D 01 03 | 00 00 00 11 | 00 00 00 2A | 00 00 00 00 05 F5 E1 00 | 01 E8 | 00 00 | payload…`

## Sequence

1. `PROBE` → `PROBE_ACK` (3 tries, 500 ms each): is the server reachable?
2. `START` → `START_ACK`: the server resets its counters for `test_id`.
3. `DATA seq=0…N−1` at the configured rate → `ECHO` for each one.
4. The client waits 1 s after the last send (drain), then any packet without an echo is lost.
5. `END` → `REPORT` (server_rx, server_dup, server_ooo), which splits loss into upstream and downstream.

## Client event lines (stdout, one JSON object per line)

`probe`, `start`, `pkt`, `dup`, `late`, `lost`, `tick`, `report`, `done`, `error`. See the header
comment of `c/client/client.c`. `send_us` and `recv_us` are relative to the start of the DATA phase.

Client exit codes: 0 ok, 1 runtime error, 2 server unreachable, 3 bad arguments.
