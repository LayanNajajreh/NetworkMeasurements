# Network Measurements

A Computer Networks lab project: a C UDP relay measures a sequential client/server exchange,
a small C TFTP server provides the workload, and a Python Qt GUI displays telemetry.

```text
Windows TFTP client -> relay (UDP 69) -> server VM (UDP 69)
                          -> local GUI telemetry (UDP 5006)
```

## Build and run on Windows

Install MSYS2 UCRT64 GCC and Make. In a terminal at the project root:

```powershell
$env:Path = "C:\msys64\ucrt64\bin;" + $env:Path
mingw32-make -C c
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python gui.py
```

Enable Windows **TFTP Client** through Windows Features. Select `.venv` as the VS Code
Python interpreter to run `gui.py` with the Run button. GUI Start resets statistics,
charts, diagnoses, and old session rows. Only one test transfer can run at a time.

On a separate Windows Server 2016 VM, copy the rebuilt `c/build/tftp_server.exe`
into the desired directory and run it there; files live in its `shared/` directory.
Use a VirtualBox host-only network, for example host `192.168.56.1/24` and guest
`192.168.56.20/24`. Point the GUI at the actual guest IP and UDP 69.

### Port conflicts and firewall

The server requires exclusive use of UDP 69 and its file-list port, normally 5006.
Windows Deployment Services (`WDSServer`) can already own UDP 69, including after a VM
restart. Inspect it before testing:

```cmd
netstat -ano -p udp | findstr ":69 "
sc query WDSServer
```

If this is your isolated lab VM and WDS is not needed, stop it for the test with
`net stop WDSServer`, then start the project server. Exclusive binding now fails clearly
instead of sharing UDP 69 with an existing listener. This project does not disable Windows
services automatically. Allow inbound UDP 69 and UDP 5006 from the client host on the VM.

The GUI's Windows TFTP utility requires **listen port 69**. The server and GUI normally
run on different hosts because both default to port 5006. For same-host/manual tests,
ports can be selected explicitly:

```text
tftp_server [transfer_port] [list_port]
network_measurements <listen_port> <server_IPv4> <server_port> [telemetry_port]
```

GUI environment variables `NM_TELEMETRY_PORT` and `NM_LIST_PORT` override the local
telemetry receiver and remote server file-list port respectively. GUI file-list queries
use a separate socket; telemetry listens only on loopback. These are lab services without
authentication; do not expose them to untrusted networks.

## Metrics and outcomes

| Display | Meaning |
|---|---|
| Response time | Local elapsed time from forwarding a request to receipt of a matching server reply; includes server processing |
| Jitter | Mean absolute difference between successive accepted response-time samples within a session |
| Throughput | Directional UDP payload bits divided by the actual reporting interval; excludes IP/UDP headers |
| Repeated payloads | Immediate identical datagrams in one direction within one session; **not measured packet loss** |
| Session rate | TFTP useful bytes / measured duration; generic UDP uses aggregate payload bytes |
| Transfer complete | Final DATA block and its ACK were observed; verify hashes separately |
| Transfer failed | Protocol error, forwarding error, or nonzero native TFTP client exit |
| Transfer incomplete | TFTP session timed out or was superseded before completion |

Per-interval timing aggregation uses actual timing sample counts, not packet counts.
Missing timing samples are classified as unavailable. The relay resets duplicate caches
and jitter history between sessions. A repeated initial TFTP request remains in the same
session. Completion is protocol driven; an idle timeout does not imply success.
Generic sessions end after 1.5 seconds idle, TFTP sessions after 8 seconds idle.

### Supported scope

The relay supports **one active client at a time**. It rejects a second TFTP client with
a busy response rather than overwriting the original client's return address. TFTP
timing matches opcode/block pairs and omits retransmission-ambiguous samples. Generic
UDP timing assumes sequential request/reply traffic; overlapping requests suppress
ambiguous timing. Reordering across distinct older blocks and fully concurrent flows
are not implemented. The demo server uses fixed transfer ports, 512-byte blocks, and
octet mode without option negotiation; it is not a full general-purpose TFTP server.

The server validates packet lengths, opcode framing, and request mode before accessing
payloads, checks file writes/flushes, resends its initial response for duplicate requests,
and remembers a completed upload for 10 seconds to recover a lost final ACK. Retry
packets during that grace period are forwarded without creating a second completed
measurement session. The service keeps its existing one-second / five-retry policy.

## Validation

Build first, then run the regression suite from the repository root:

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

Tests launch isolated C server and relay subprocesses on temporary high UDP ports, with
temporary files. They cover boundary-length and 1 MiB binary round trips and SHA-256
integrity, retry behavior, final-ACK recovery, failure statuses, session resets, framing,
busy-client isolation, interval metadata, invalid CLI values, port conflicts, metric
weighting, and offscreen Qt GUI regression checks. Qt tests require requirements.txt;
they are explicitly skipped if Qt packages are absent. They do not alter your VM or WDS.

For a manual VM smoke test, rebuild both binaries and replace the server executable in
the VM (stop it before copying), restart the GUI, upload/download a known binary, compare
`Get-FileHash` values, and capture DATA/ACK pairs with Wireshark on the host-only adapter.
Old screenshots and report measurements describe the pre-fix version; rerun the lab if
you need measurements of the updated implementation.

## Linux lab

`make -C c` builds the same programs with POSIX monotonic timing. Privileged port 69
requires appropriate permissions; high ports are convenient for automated/manual socket
clients. `scripts/vm_setup.sh` installs build tools, copies the source and builds the
current binaries. It prints the required network/firewall configuration instead of
rewriting network configuration or deleting an existing checkout. The optional netem
scripts require Linux `tc`; set `IFACE` explicitly if automatic host-only detection fails.
