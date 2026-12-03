# NetMetrics: what to install

This list follows the project blueprint: a C UDP client on Windows, a C UDP server in an
Ubuntu Server VM, and a Python/PySide6 desktop app that stores results in SQLite.

## 1. What this laptop already has (checked 2026-11-29)

| Item | Status |
|---|---|
| Windows 11 Pro | ✅ |
| Python 3.12.4 (`python`, `py -3.12`) | ✅ Good. Use 3.12 for the venv; PySide6 supports it |
| VirtualBox + "VirtualBox Host-Only Ethernet Adapter" at `192.168.56.1` | ✅ |
| Wireshark 4.6.7 + Npcap | ✅ (tshark is in `C:\Program Files\Wireshark`, not on PATH) |
| Git 2.47, VS Code | ✅ |
| **C compiler (gcc) + make on Windows** | ❌ install (step 2) |
| **iperf3** | ❌ install (step 4, optional reference tool) |
| **PySide6, pyqtgraph, pytest** | ❌ install into a venv (step 3) |
| **Ubuntu 24.04 VM** | VM "NetMetrics-Ubuntu" created; install Ubuntu in it (step 5) |

## 2. C compiler on Windows: MSYS2 + MinGW-w64 GCC

```powershell
winget install --id MSYS2.MSYS2 -e
```

Then open **"MSYS2 UCRT64"** from the Start menu and run:

```sh
pacman -Syu          # the window may close; reopen it and run the next line
pacman -S --needed mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-make
```

Add the compiler to your user PATH (PowerShell, once), then **open a new terminal**:

```powershell
[Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path","User") + ";C:\msys64\ucrt64\bin", "User")
```

Check it, then build the client, the server and the protocol test:

```powershell
gcc --version
mingw32-make -C c
.\c\build\test_protocol.exe
```

## 3. Python virtual environment and packages

From the project folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**Avast on this PC:** Avast's HTTPS scanning makes the venv's old pip 24.0 fail with
`CERTIFICATE_VERIFY_FAILED`. Upgrade pip once with
`python -m pip install --use-feature=truststore --upgrade pip`. pip 26+ uses the Windows certificate
store by default, so `pip install -r requirements.txt` then works.

If `Activate.ps1` is blocked, run this once and try again:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

`requirements.txt` installs **PySide6** (GUI), **pyqtgraph** (live charts, pulls in numpy) and
**pytest**. `sqlite3`, `json` and `statistics` are built into Python, so they need no install.

## 4. iperf3 (optional reference tool)

```powershell
winget install --id ar51an.iPerf3 -e
```

If winget cannot find that ID, run `winget search iperf3` and pick the Windows build. In the VM it is
just `sudo apt install iperf3`.

## 5. Ubuntu 24.04 VM (VirtualBox): "NetMetrics-Ubuntu"

This uses the Ubuntu 24.04.3 **Desktop** ISO already on this PC
(`C:\Software\ISOs\ubuntu-24.04.3-desktop-amd64.iso`). For the project it works exactly like
Ubuntu Server (gcc, tc/netem, ufw); it just needs more RAM.

The VM was created with VBoxManage:

| Setting | Value |
|---|---|
| RAM / CPU / disk | 4 GB, 2 vCPU, 30 GB dynamic VDI |
| Adapter 1 | NAT (internet for apt) |
| Adapter 2 | Host-only, "VirtualBox Host-Only Ethernet Adapter" |
| Shared folder | `netmetrics` → this project folder, **read-only** |
| Server IP | **`192.168.56.10`** static. VirtualBox's DHCP server hands out `.101–.254` on this network, so `.10` can never collide |

### Install Ubuntu (in the VM window)

1. Choose **Install Ubuntu**, then the defaults ("Interactive installation", "Default selection").
   Choose **Erase disk and install Ubuntu** (this is only the VM's empty virtual disk).
2. Choose your own username and password.
3. When it asks you to restart, press Enter. If it boots the installer again, use
   Devices → Optical Drives → Remove disk, then reset the VM.

### Configure it (in a terminal inside the VM: Ctrl+Alt+T)

```sh
sudo apt update && sudo apt install -y virtualbox-guest-utils
sudo mount -t vboxsf -o ro netmetrics /mnt
bash /mnt/scripts/vm_setup.sh
```

`scripts/vm_setup.sh` installs build-essential, iproute2, iperf3, ufw, openssh-server and tcpdump. It then:

- sets `192.168.56.10/24` on the host-only interface (NetworkManager),
- allows 22/tcp, 5005/udp and 5201 (iperf3) through ufw,
- copies `c/` and `scripts/` to `~/netmetrics`,
- builds the server and runs the protocol test.

You can run it again at any time; to pick up code changes, remount and rerun it.

### Start the server and check from Windows

```sh
~/netmetrics/c/build/netmetrics_server --port 5005
```

```powershell
ping 192.168.56.10
python -m app.cli probe
python -m app.cli run --duration 10 --note "first VM test"
```

## 6. VS Code extensions (optional but useful)

```powershell
code --install-extension ms-vscode.cpptools
code --install-extension ms-python.python
code --install-extension ms-vscode-remote.remote-ssh
```

## 7. Wireshark for evidence

Capture on **"VirtualBox Host-Only Ethernet Adapter"** with display filter `udp.port == 5005`.
Every NetMetrics payload starts with `4E 4D`. From the command line:

```powershell
& "C:\Program Files\Wireshark\tshark.exe" -i "Ethernet" -f "udp port 5005" -w docs\captures\baseline.pcapng
```

(`Ethernet` is the Windows name of the host-only adapter on this laptop.)
