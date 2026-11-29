#!/usr/bin/env python3
"""PreToolUse hook for Write, Edit, MultiEdit and NotebookEdit: a seat writes only inside its TEAM.yaml write_scopes.

  hook:     python3 -B "$CLAUDE_PROJECT_DIR"/_tools_/claude-hooks/write_scope_guard.py [--seat KEY]   (Write|Edit|MultiEdit|NotebookEdit and the schedule tools)
  dry run:  python3 -B _tools_/claude-hooks/write_scope_guard.py --explain SEAT PATH [PATH ...]   (exit 1 when any path is refused)

A session that is no seat (the owner's own) is not held to a scope: the guard answers nothing and the tool runs. A seat in shadow
mode (`<state>/shadow.json`, see claude_seats.py shadow) may write nothing and schedule nothing: every file write and every
Cron/ScheduleWakeup call is refused. A seat's
write inside the repository is allowed when its longest matching scope includes the path; the logs folder and the seat's own
`_seats_/<seat>/` folder are always its own; `.claude/` and `_tools_/claude-hooks/` (what binds the seats) and the state
folder (the ledgers) are never a seat's. A path outside the repository is not a repository path and is allowed, except the
state folder. LASTWAR_SCOPE_MODE=warn logs a refusal and lets the write through (pilot debugging only).

An unreadable roster or payload fails open and is logged as `error`: a guard that locks every seat out on a parse error is
worse than one the watchdog reports. Bash is not covered (a shell redirect writes anywhere); the integrator's per-pull-request
scope check is the second line. Exit 0 always; a refusal is the JSON answer on stdout.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import hook_common as hc

TOOL_PATH_FIELD = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
SCHEDULE_TOOLS = ("CronCreate", "CronDelete", "ScheduleWakeup")


def target(payload: dict, repo: Path):
    field = TOOL_PATH_FIELD.get(str(payload.get("tool_name") or ""))
    raw = (payload.get("tool_input") or {}).get(field) if field else None
    if not isinstance(raw, str) or not raw:
        return None
    base = Path(payload.get("cwd") or repo)
    return Path(os.path.realpath(raw if os.path.isabs(raw) else base / raw))


def decide(payload: dict, repo: Path, argv) -> tuple[str, str, str]:
    """(verdict, reason, seat): verdict is allow, deny or skip (not a path write or not a seat)."""
    seats = hc.team_seats(repo)
    seat = hc.resolve_seat(payload, seats, hc.option(argv, "--seat"))
    path = target(payload, repo)
    tool = str(payload.get("tool_name") or "")
    if seat and seat in hc.shadow_seats() and (tool in TOOL_PATH_FIELD or tool in SCHEDULE_TOOLS):
        what = "schedule anything" if tool in SCHEDULE_TOOLS else "write a file"
        return "deny", (f"the {seat} seat is in shadow mode (phase 2 of the move to Claude Code): it may not {what} until the owner "
                        "lifts shadow mode at the cutover. Read, reply in the four-line format and wait"), seat
    if path is None or seat is None:
        return "skip", "", seat or ""
    state = Path(os.path.realpath(hc.state_dir()))
    if path == state or state in path.parents:
        return "deny", f"{seat} may not write the hook state folder (the heartbeat and the ledgers are not a seat's to edit)", seat
    try:
        rel = path.relative_to(Path(os.path.realpath(repo))).as_posix()
    except ValueError:
        return "allow", "outside the repository", seat
    for protected in hc.PROTECTED:
        if rel == protected.rstrip("/") or rel.startswith(protected):
            return "deny", (f"{rel} is outside every seat's write scope: {protected} holds what binds the seats; "
                            "propose the change to the owner (a pull request from a session that is no seat)"), seat
    if rel.startswith(hc.ALWAYS_WRITABLE) or rel.startswith(f"_seats_/{seat}/"):
        return "allow", "always writable", seat
    include, exclude = seats[seat]
    ok, scope = hc.in_write_scope(rel, include, exclude)
    if ok:
        return "allow", scope, seat
    where = f"excluded by {scope!r}" if scope else "in none of its write_scopes"
    return "deny", (f"{rel} is outside the write scope of the {seat} seat ({where}). A change outside it is a proposal to the "
                    "owning seat, never an edit (_seats_/SEAT-PROTOCOL.md, Rules)"), seat


def explain(seat: str, paths: list[str]) -> int:
    """Dry run against the real roster: what the hook would answer for SEAT writing each PATH. Writes nothing, logs nothing."""
    repo = hc.root()
    if seat not in hc.team_seats(repo):
        print(f"write_scope_guard: {seat} is not a seat in TEAM.yaml", file=sys.stderr)
        return 2
    refused = 0
    for raw in paths:
        payload = {"tool_name": "Write", "cwd": str(repo), "agent_type": f"{hc.SEAT_PREFIX}{seat}", "tool_input": {"file_path": raw}}
        verdict, reason, _ = decide(payload, repo, [])
        refused += verdict == "deny"
        print(f"{'DENY ' if verdict == 'deny' else 'allow'} {seat:<12} {raw}" + (f"  - {reason}" if verdict == "deny" else f"  ({reason})"))
    return 1 if refused else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--explain"]:
        return explain(argv[1], argv[2:]) if len(argv) > 2 else 2
    payload = hc.read_payload()
    ledger = hc.state_dir() / "scope-ledger.jsonl"
    try:
        verdict, reason, seat = decide(payload, hc.root(), argv)
    except Exception as exc:                                       # fail open, loudly in the ledger
        hc.append_jsonl(ledger, {"ts": hc.now_iso(), "verdict": "error", "error": type(exc).__name__,
                                 "session_id": payload.get("session_id")})
        return 0
    if verdict == "deny":
        warn = os.environ.get("LASTWAR_SCOPE_MODE") == "warn"
        hc.append_jsonl(ledger, {"ts": hc.now_iso(), "verdict": "warned" if warn else "denied", "seat": seat,
                                 "session_id": payload.get("session_id"), "tool": payload.get("tool_name"), "reason": reason[:300]})
        if not warn:
            hc.deny(reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
