---
title: Claude Hooks
created: 2026-11-28T10:00:00Z
modified: 2026-12-01T02:40:00Z
version: 0.2.1
description: The Claude Code hooks that hold a seat to its write scope, keep computer use to the operator's device-token lease, and write each seat's heartbeat
---

# Claude hooks

Under the Claude Code harness (OD-20261126-03) the rules in [the seat protocol](../../_seats_/SEAT-PROTOCOL.md) are also enforced at the
tool. Three hook scripts, wired in the committed `.claude/settings.json`, share `hook_common.py`. Each reads the hook payload on stdin
and exits 0; a refusal is the JSON answer `permissionDecision: deny` on stdout.

| Script | Event | Does |
|---|---|---|
| `write_scope_guard.py` | PreToolUse on Write, Edit, MultiEdit, NotebookEdit, CronCreate, CronDelete, ScheduleWakeup | refuses a seat's write outside its TEAM.yaml `write_scopes`, and every write and schedule of a seat in shadow mode; `--explain SEAT PATH...` is a dry run |
| `computer_use_guard.py` | PreToolUse on `mcp__computer-use__*` | allows computer use only to the operator session holding a live device-token lease; logs every call |
| `heartbeat.py` | SessionStart, Stop, StopFailure, Notification | writes `<state>/heartbeat/<seat>.json` and a row of `<state>/events.jsonl` for the watchdog |

**Who a session is.** A seat is started with `--agent lastwar-<seat>` ([claude-seats](../claude-seats/INDEX.md) generates the agent
files), so the payload's `agent_type` names the seat. SessionStart remembers `session id -> seat`, so a subagent inside a seat is still held
to its scope. `--seat KEY` or `LASTWAR_SEAT` is the last resort. A session that is no seat (the owner's own) is not held to a write
scope and leaves no heartbeat.

**Write scope.** The longest matching scope wins; an exclusion beats an inclusion of the same length; a path no scope matches is out of
scope. A scope's first word is the path, a trailing `/` is a folder, `*` is one segment, and a literal date segment (`_records_/2026-11-22/`)
is any day. Always a seat's own: `_logs_/` and `_seats_/<seat>/`. Never a seat's: `.claude/`, `_tools_/claude-hooks/` (what binds the
seats; the owner changes them in a pull request from a session that is no seat) and the state folder. `..` and symlinks are resolved
first. The shell is not covered; the integrator's pull-request scope check is the second line. A broken roster or payload fails open,
logged as `error`. `LASTWAR_SCOPE_MODE=warn` logs a refusal and lets the write through (pilot debugging). A seat listed in `<state>/shadow.json` (`claude_seats.py shadow`) is read-only until the cutover: no write, not even its own folders, and no schedule.

**Computer use.** Allowed only to the operator seat while `_queue_/claimed/device-token.md` holds a live lease whose `claimed_by` is
`operator`, the session id or `session-<id>` (`queue.py token-acquire --executor operator`). From a worktree the guard reads the main checkout's token, as queue.py does. It fails closed, the owner's own sessions
included. Every call is a row in `<state>/cu-ledger.jsonl`: tool name, seat, session, verdict, reason; never the arguments. The agent
files also deny `mcp__computer-use` to every other seat, and the settings deny `_tools_/cu_bridge.py` and pushes to `main`.

**State folder.** `LASTWAR_STATE_DIR` or `~/.claude/lastwar/`. Rows hold ids, seat keys, tool names, repository paths and reason codes;
no prompt text, tool arguments or notification messages. The repository root is `LASTWAR_ROOT` or two folders above the scripts. [claude-watchdog](../claude-watchdog/INDEX.md) reads the ledgers.

Tests run the scripts as Claude Code does: `python3 -m unittest discover -s _tools_/claude-hooks`.
