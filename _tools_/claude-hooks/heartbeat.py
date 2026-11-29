#!/usr/bin/env python3
"""Lifecycle hook (SessionStart, Stop, StopFailure, Notification): a seat's heartbeat for the watchdog.

  hook:  python3 -B "$CLAUDE_PROJECT_DIR"/_tools_/claude-hooks/heartbeat.py [--seat KEY]

For a session that is a seat it writes `<state>/heartbeat/<seat>.json` (the last event, its time, the session id, a status of
started, idle, failed or waiting, and counters) and appends one row to `<state>/events.jsonl`. SessionStart also remembers
which seat a session id is, so the guards still know the seat when a later payload carries no agent_type. Sessions that are no
seat leave no trace. The rows hold event names, ids, a notification type and a short error type; never prompt text, a
notification message or a transcript line. Exit 0 always, and silent: a heartbeat that blocks a seat is worse than a missed one.
"""
from __future__ import annotations

import json
import re
import sys

import hook_common as hc

STATUS = {"SessionStart": "started", "Stop": "idle", "StopFailure": "failed", "Notification": "waiting"}
SHORT = re.compile(r"^[A-Za-z0-9_ .:-]{1,60}$")


def short(value) -> str | None:
    return value if isinstance(value, str) and SHORT.match(value) else None


def beat(payload: dict, repo, argv) -> dict | None:
    event = str(payload.get("hook_event_name") or "")
    if event not in STATUS:
        return None
    seats = hc.team_seats(repo)
    seat = hc.resolve_seat(payload, seats, hc.option(argv, "--seat"))
    session_id = str(payload.get("session_id") or "")
    if seat is None:
        return None
    if event == "SessionStart":
        hc.remember_session(session_id, seat)
    path = hc.state_dir() / "heartbeat" / f"{seat}.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    detail = short(payload.get("notification_type")) or short(payload.get("error_type")) or short(payload.get("source"))
    row = {"seat": seat, "session_id": session_id, "event": event, "status": STATUS[event], "ts": hc.now_iso(),
           "detail": detail, "starts": int(old.get("starts", 0)) + (event == "SessionStart"),
           "stops": int(old.get("stops", 0)) + (event == "Stop"), "failures": int(old.get("failures", 0)) + (event == "StopFailure")}
    if event == "Stop":
        row["last_stop"] = row["ts"]
    elif old.get("last_stop"):
        row["last_stop"] = old["last_stop"]
    hc.atomic_write(path, json.dumps(row, sort_keys=True) + "\n")
    hc.append_jsonl(hc.state_dir() / "events.jsonl", {k: row[k] for k in ("ts", "seat", "session_id", "event", "detail")})
    return row


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        beat(hc.read_payload(), hc.root(), argv)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
