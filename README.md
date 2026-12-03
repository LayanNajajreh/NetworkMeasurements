<<<<<<< HEAD
# Network Measurements - response time, throughput and statistics for any UDP client/server

Computer Networks course project. Network Measurements is a measurement tool that sits **between a client and
its server**. The client sends to the tool instead of the server; the tool passes every packet on
and measures the connection. The client and the server are not changed at all.

```
 client  ---- request ---->  network_measurements  ---- request ---->  server
         <---- answer -----  (measures)  <---- answer -----
```

**Response time** = the time from passing a request to the server until the server's answer comes back
through the tool (a timestamp when the request goes out, another when the answer arrives).

Example application used in the demo: TFTP file transfer (standard protocol on UDP, RFC 1350).

```
Windows PC                                                     Windows Server 2016 VM 192.168.56.20
  tftp -i 127.0.0.1 put file -> network_measurements (UDP 69) ---------> tftp_server.exe (UDP 69)
  gui.py  <-- numbers every second (UDP 5006)
```

## Files

| File | What it does |
|---|---|
| `c/network_measurements.c` | **the tool**: `socket()`, `bind()`, `select()`, `recvfrom()`, `sendto()`. Passes packets client <-> server, measures them, prints and sends the numbers every second |
| `c/tftp_server.c` | the example application: a plain TFTP server (no measurements inside) |
| `gui.py` | the window: starts the tool, shows live numbers, statistics, 4 charts, activity; Upload / Download buttons run Windows' `tftp` through the tool |

## What the tool measures

| Measurement | How |
|---|---|
| Response time | time from forwarding a request to the server until its answer arrives (min / avg / max) |
| Jitter | average \|response time - previous response time\| |
| Throughput | bytes per second, to the server and from the server |
| Requests / answers | packets from the client / packets from the server |
| Lost / resent | the same packet sent again = the sender got no answer in time |
| Transfers | traffic that starts after a quiet moment is one transfer; it ends after 1.5 s without packets. For TFTP the tool reads the file name and direction from the first packet (RRQ / WRQ) and adds up the file bytes in the DATA packets. Each finished transfer is one row in the window's *Transferred files* table: name, direction, size, duration, throughput, response time, packets, resent |

## Run

**Server VM** (Administrator Command Prompt):
```
net stop WDSServer /y
cd /d C:\NetworkMeasurements
tftp_server.exe
```
`WDSServer` (Windows Deployment Services) also uses UDP 69 on this server, so stop it first.

**Windows PC** (one time, PowerShell as Administrator): `dism /online /Enable-Feature /FeatureName:TFTP`

```
.venv\Scripts\python gui.py
```
The window starts the tool (listen on 69, server 192.168.56.20:69). Click **Upload** / **Download**, or
in any terminal: `tftp -i 127.0.0.1 put report.pdf` - the client talks to the tool, the tool to the server.

The tool also runs alone, for any other UDP application: `c\build\network_measurements.exe 9000 <server ip> <server port>`,
then point the client at this PC, port 9000.

Notes:
- Windows' `tftp` accepts only English (ASCII) file names on the server side. The Upload button picks an English
  name by itself; in a terminal give one: `tftp -i 127.0.0.1 put "تقرير.pdf" report.pdf`.
- The TFTP server handles one transfer at a time; a second client meanwhile gets "Connect request failed".
- Download saves to the Downloads folder; if the name is taken it saves as `name (1).ext`.

Build after a change: `mingw32-make -C c` (needs MSYS2 UCRT64 gcc first in PATH).
=======

>>>>>>> f0ece8d4bd133458c3926892bd770fef5f7bf5fa
