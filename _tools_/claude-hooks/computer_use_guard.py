#!/usr/bin/env python3
"""PreToolUse hook for Claude Code's built-in computer use: only the operator session that holds the device-token lease may use it.

  hook:  python3 -B "$CLAUDE_PROJECT_DIR"/_tools_/claude-hooks/computer_use_guard.py [--seat KEY]

SEAT-PROTOCOL says nobody but the operator sends input to the game, and the device token (`queue.py token-acquire`, the file
`_queue_/claimed/device-token.md`) is what keeps two runs off the desktop. This guard is the same rule at the tool: a computer
use call runs only when the session is the operator seat AND a live lease names it (claimed_by is `operator`, the session id or
`session-<id>`). Every other session gets a refusal that says what to do, and every call, allowed or refused, is one row in
`cu-ledger.jsonl` (tool name, seat, session, verdict, reason; never the tool's arguments, which can hold typed text).

Unlike the write guard it fails CLOSED: an unreadable payload, roster or token is a refusal, because a stray click in the game is
not undone by the watchdog. The owner's own sessions are held to the same rule; to use the desktop from one, acquire the token
for it first. Exit 0 always; a refusal is the JSON answer on stdout.
"""
from __future__ import annotations

import sys

import hook_common as hc


def decide(payload: dict, repo, argv) -> tuple[bool, str, str]:
    """(allowed, reason, seat)."""
    seats = hc.team_seats(repo)
    session_id = str(payload.get("session_id") or "")
    seat = hc.resolve_seat(payload, seats, hc.option(argv, "--seat"))
    if not seats:
        return False, "the roster (TEAM.yaml) could not be read", ""
    if seat != "operator":
        who = f"the {seat} seat" if seat else "a session that is no seat"
        return False, (f"computer use belongs to the operator seat alone; {who} may not open it "
                       "(_seats_/SEAT-PROTOCOL.md, Rules)"), seat or ""
    token = hc.read_token(repo)
    if not token:
        return False, "no device token is held: run `python3 _tools_/queue.py token-acquire --executor operator` first", seat
    if not hc.lease_live(token):
        return False, (f"the device-token lease of {token.get('claimed_by', '?')} ended at {token.get('lease_until', '?')}: "
                       "renew it with `token-acquire --executor operator`"), seat
    if not hc.holder_matches(token, seat, session_id):
        return False, (f"the device token is held by {token.get('claimed_by', '?')} until {token.get('lease_until', '?')}, "
                       "not by this session"), seat
    return True, f"lease held until {token.get('lease_until')}", seat


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    payload = hc.read_payload()
    try:
        allowed, reason, seat = decide(payload, hc.root(), argv)
    except Exception as exc:                                       # fail closed
        allowed, reason, seat = False, f"the guard could not decide ({type(exc).__name__})", ""
    try:
        hc.append_jsonl(hc.state_dir() / "cu-ledger.jsonl",
                        {"ts": hc.now_iso(), "verdict": "allowed" if allowed else "refused", "seat": seat,
                         "session_id": payload.get("session_id"), "tool": payload.get("tool_name"), "reason": reason[:300]})
    except OSError:
        if allowed:                                                  # an action with no row in the ledger does not run
            allowed, reason = False, "the computer-use ledger could not be written"
    if not allowed:
        hc.deny(reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
