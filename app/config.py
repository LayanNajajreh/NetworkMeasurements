"""Settings from config/settings.json, with defaults and paths resolved from the project root."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_FILE = ROOT / "config" / "settings.json"

DEFAULTS = {
    "server_ip": "192.168.56.10",
    "server_port": 5005,
    "client_path": "c/build/client",
    "db_path": "data/netmetrics.db",
    "timeout_ms": 1000,
}

# Limits enforced by the New Test form and the CLI (see blueprint "Assumptions").
LIMITS = {"duration_s": (5, 120), "packet_size": (64, 1472), "rate_pps": (1, 2000)}
MODES = {
    "latency": {"rate_pps": 50, "packet_size": 64},
    "throughput": {"rate_pps": 1000, "packet_size": 1400},
    "custom": {},
}


def _resolve(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else ROOT / path


def load_settings(path: Path = SETTINGS_FILE) -> dict:
    settings = dict(DEFAULTS)
    if path.exists():
        settings.update(json.loads(path.read_text(encoding="utf-8")))
    client = _resolve(settings["client_path"])
    if sys.platform == "win32" and client.suffix == "":
        client = client.with_suffix(".exe")
    settings["client_path"] = client
    settings["db_path"] = _resolve(settings["db_path"])
    return settings
