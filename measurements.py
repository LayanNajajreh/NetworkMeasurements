"""Pure telemetry calculations, shared by the GUI and regression tests."""
import math
from pathlib import PureWindowsPath

LIMITS = {"rt": (20, 100), "jitter": (5, 20)}

def mb(n):
    return f"{n} B" if n < 1024 else f"{n / 1048576:.2f} MiB"

def summarize(ticks):
    req = sum(t["req"] for t in ticks)
    resp = sum(t["resp"] for t in ticks)
    resent = sum(t["resent"] for t in ticks)
    rt_n = sum(t["rt_n"] for t in ticks)
    jit_n = sum(t["jit_n"] for t in ticks)
    return {"req": req, "resp": resp, "resent": resent, "rt_n": rt_n, "jit_n": jit_n,
            "rt": sum(t["rt_ms"] * t["rt_n"] for t in ticks) / rt_n if rt_n else None,
            "jitter": sum(t["jitter_ms"] * t["jit_n"] for t in ticks) / jit_n if jit_n else None}

def diagnose(s):
    status=s.get("status", "active")
    if status in ("protocol_error", "forward_error", "client_error"):
        return "bad", "Transfer failed", "A protocol, forwarding, or client error was reported."
    if status in ("timeout", "incomplete"):
        return "bad", "Transfer incomplete", "Completion was not confirmed."
    if s["req"] == 0 and s["resp"] == 0:
        return "idle", "Waiting", "No traffic yet."
    if s["resp"] == 0:
        return "warn", "No replies observed", "Check the server address, service, and firewall."
    if s["resent"]:
        return "warn", "Repeated packets observed", f"{s['resent']} repeated payloads; packet loss is not directly measured."
    if s.get("rt") is None:
        return "idle", "Timing unavailable", "No matched response-time samples."
    if s["rt"] >= 100:
        return "warn", "High response time", "Observed delay includes network and server processing."
    if (s.get("jitter") or 0) >= 20:
        return "warn", "Variable response time", "Successive response times differ by at least 20 ms on average."
    if status=="complete":
        return "good", "Transfer complete", "Final acknowledgment observed; verify file hashes for integrity."
    return "good", "Replies observed", "Timing is available; packet loss is not directly measured."

NUMERIC=("up","down","req","resp","resent","rt_n","jit_n","rt_ms","jitter_ms")
TICK_EXTRA=("interval_s","file_bytes","rt_min_ms","rt_max_ms","all_up","all_down","all_req",
            "all_resp","all_resent","all_rt_ms","all_rt_min_ms","all_rt_max_ms","all_jitter_ms")
def valid_event(r):
    if not isinstance(r,dict) or r.get("ev") not in ("tick","start","done"): return False
    if not isinstance(r.get("session_id"),int) or not isinstance(r.get("client"),str): return False
    needed=NUMERIC+TICK_EXTRA if r["ev"]=="tick" else NUMERIC+("size","secs","mbps")
    if any(not isinstance(r.get(k),(int,float)) or isinstance(r[k],bool) or
           not math.isfinite(r[k]) or r[k]<0 for k in needed): return False
    if r["ev"]=="tick":
        return r["interval_s"]>0 and all(isinstance(r.get(k),str) for k in ("file","dir"))
    return all(isinstance(r.get(k),str) for k in ("name","dir","status"))

def parse_file_list(data):
    if not data.startswith(b"FILES"): raise ValueError("invalid file list")
    files=[]
    for line in data.decode("utf-8",errors="strict").split("\n")[1:]:
        name,size=line.rsplit("|",1)
        if not name or name in (".","..") or PureWindowsPath(name).name!=name or any(c in name for c in '/\\:'):
            raise ValueError("unsafe remote filename")
        n=int(size)
        if n<0: raise ValueError("negative file size")
        files.append((name,n))
    return files
