"""Turns one JSON line printed by the C client into a validated event dict."""
from __future__ import annotations

import json

# Event name -> fields that must be present (all numeric unless listed in _STRING_FIELDS).
REQUIRED = {
    "probe": ("ok",),
    "start": ("test_id", "rate", "size", "duration"),
    "pkt": ("seq", "send_us", "recv_us", "rtt_us", "bytes", "flag"),
    "dup": ("seq",),
    "late": ("seq",),
    "lost": ("seq", "send_us"),
    "tick": ("t", "sent"),
    "report": ("available",),
    "done": ("sent", "received"),
    "error": ("msg",),
}
_STRING_FIELDS = {"flag", "msg"}
_BOOL_FIELDS = {"ok", "available"}


class ParseError(ValueError):
    pass


def parse_line(line: str) -> dict:
    line = line.strip()
    if not line:
        raise ParseError("empty line")
    try:
        obj = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ParseError(f"not JSON: {exc.msg}") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("ev"), str):
        raise ParseError("missing 'ev'")
    ev = obj["ev"]
    if ev not in REQUIRED:
        raise ParseError(f"unknown event '{ev}'")
    for key in REQUIRED[ev]:
        if key not in obj:
            raise ParseError(f"'{ev}' event without '{key}'")
        value = obj[key]
        if key in _STRING_FIELDS:
            ok = isinstance(value, str)
        elif key in _BOOL_FIELDS:
            ok = isinstance(value, bool)
        else:
            ok = isinstance(value, int) and not isinstance(value, bool) and value >= 0
        if not ok:
            raise ParseError(f"bad value for '{key}' in '{ev}' event")
    if ev == "pkt" and obj["flag"] not in ("ok", "ooo"):
        raise ParseError("pkt flag must be 'ok' or 'ooo'")
    return obj
