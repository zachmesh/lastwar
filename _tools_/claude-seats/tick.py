#!/usr/bin/env python3
"""tick: the coordinator's clock outside any session (owner order OD-20261126-03, gate G4 fallback).

A schedule made inside a seat session lives only in that session's process, and the Desktop app drops idle seat processes, so the
coordinator's clock is a launchd job that runs this every 15 minutes:

  tick.py --seat coordinator --session UUID --message TEXT [--team TEAM.yaml] [--retries 2] [--retry-wait 60]

It hands the message to the seat with `claude_seats.py send` (a headless resume, never into a session a Desktop process holds). Exit 3
from send (a Desktop process holds the seat) is retried `--retries` times `--retry-wait` seconds apart, then recorded as `skipped`
with exit 0. Every run appends one row to `<state>/ticks.jsonl`: UTC time, seat, outcome, send's exit code and the reply's length,
never the message or the reply. Any other failure is recorded and exits 1. `--auth-check` also records `claude auth status`
loggedIn once, to show the sign-in works inside the job. The state folder is LASTWAR_STATE_DIR or ~/.claude/lastwar.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEATS = HERE / "claude_seats.py"


def state_dir() -> Path:
    return Path(os.environ.get("LASTWAR_STATE_DIR") or "~/.claude/lastwar").expanduser()


def record(row: dict) -> None:
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    row = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **row}
    with (folder / "ticks.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")


def logged_in() -> object:
    claude = os.environ.get("CLAUDE_BIN") or "claude"
    try:
        out = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        return json.loads(out.stdout).get("loggedIn")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="hand one tick to a seat with claude_seats.py send and record the outcome")
    p.add_argument("--seat", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--message", required=True)
    p.add_argument("--team")
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--retry-wait", type=float, default=60.0)
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("--auth-check", action="store_true")
    a = p.parse_args(argv)
    extra = {"logged_in": logged_in()} if a.auth_check else {}
    cmd = [sys.executable, "-B", str(SEATS), "send", "--seat", a.seat, "--session", a.session, "--message", a.message, "--json",
           "--timeout", str(a.timeout)] + (["--team", a.team] if a.team else [])
    code, reply = None, ""
    for attempt in range(max(0, a.retries) + 1):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=a.timeout + 60, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as exc:
            record({"seat": a.seat, "outcome": "failed", "code": None, "error": type(exc).__name__, **extra})
            return 1
        code = out.returncode
        if code != 3:
            break
        if attempt < a.retries:
            time.sleep(a.retry_wait)
    if code == 3:
        record({"seat": a.seat, "outcome": "skipped", "code": 3, **extra})
        return 0
    if code == 0:
        try:
            reply = str(json.loads(out.stdout).get("reply") or "")
        except (ValueError, AttributeError):
            reply = ""
        record({"seat": a.seat, "outcome": "sent", "code": 0, "reply_chars": len(reply), **extra})
        return 0
    record({"seat": a.seat, "outcome": "failed", "code": code, **extra})
    return 1


if __name__ == "__main__":
    sys.exit(main())
