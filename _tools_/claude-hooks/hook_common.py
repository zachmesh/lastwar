"""Shared helpers of the Claude Code hooks (OD-20261126-03): who the session is, where the repository and the state live, the
seat write scopes from TEAM.yaml, the device-token lease, and the append-only ledgers.

Hook scripts import this file from their own folder. Nothing here reads or writes prompt text: a ledger row holds ids, seat
keys, tool names, paths inside the repository and a reason code.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEAT_PREFIX = "lastwar-"
SESSION_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
DATE_SEGMENT = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# What binds the seats is not editable by a seat: a change to it is a pull request from a session that is no seat.
PROTECTED = (".claude/", "_tools_/claude-hooks/")
ALWAYS_WRITABLE = ("_logs_/",)


def root() -> Path:
    return Path(os.environ.get("LASTWAR_ROOT") or HERE.parent.parent).resolve()


def state_dir() -> Path:
    return Path(os.environ.get("LASTWAR_STATE_DIR") or "~/.claude/lastwar").expanduser()


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_payload() -> dict:
    """The hook payload Claude Code writes to stdin; anything unreadable is an empty payload, never a crash."""
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")


# --- who the session is ---------------------------------------------------------------------------------------------

def team_seats(repo: Path) -> dict[str, tuple[list[str], list[str]]]:
    """Seat key to (write scopes, excluded scopes) from TEAM.yaml by line patterns: no YAML library on the hook path."""
    try:
        text = (repo / "TEAM.yaml").read_text(encoding="utf-8")
    except OSError:
        return {}
    seats: dict[str, tuple[list[str], list[str]]] = {}
    key, section = None, None
    for line in text.splitlines():
        m = re.match(r"^  - key: (\S+)\s*$", line)
        if m:
            key, section = m.group(1), None
            seats[key] = ([], [])
            continue
        if key is None:
            continue
        m = re.match(r"^    (\w+):\s*(.*)$", line)
        if m:
            section = {"write_scopes": 0, "excluded_write_scopes": 1}.get(m.group(1))
            if section is not None and m.group(2).strip() == "[]":
                section = None
            continue
        m = re.match(r"^      - (\S.*?)\s*$", line)
        if m and section is not None:
            seats[key][section].append(m.group(1))
    return seats


def shadow_seats() -> set[str]:
    """Seats in shadow mode (phase 2 of OD-20261126-03): read-only until the owner's cutover. `<state>/shadow.json` is
    {"seats": [...]}, written by `claude_seats.py shadow`; an unreadable file means none, so the guards fail open."""
    try:
        data = json.loads((state_dir() / "shadow.json").read_text(encoding="utf-8"))
        return {x for x in data.get("seats", []) if isinstance(x, str)}
    except (OSError, ValueError, AttributeError):
        return set()


def seat_from_agent_type(agent_type, seats) -> str | None:
    name = str(agent_type or "")
    key = name[len(SEAT_PREFIX):] if name.startswith(SEAT_PREFIX) else name
    return key if key in seats else None


def session_file(session_id: str) -> Path:
    return state_dir() / "sessions" / f"{session_id}.json"


def remember_session(session_id: str, seat: str) -> None:
    if SESSION_ID.match(session_id or ""):
        atomic_write(session_file(session_id), json.dumps({"session_id": session_id, "seat": seat, "ts": now_iso()}) + "\n")


def resolve_seat(payload: dict, seats, explicit: str | None = None) -> str | None:
    """The seat a session holds, or None for a session that is no seat (the owner's own sessions).

    In order: an explicit --seat argument, the payload's agent_type (the session was started with --agent lastwar-<seat>),
    the seat remembered for this session id at its start (a subagent inside a seat reports its own agent_type), and the
    LASTWAR_SEAT variable."""
    if explicit and explicit in seats:
        return explicit
    seat = seat_from_agent_type(payload.get("agent_type"), seats)
    if seat:
        return seat
    sid = str(payload.get("session_id") or "")
    if SESSION_ID.match(sid):
        try:
            seat = json.loads(session_file(sid).read_text(encoding="utf-8")).get("seat")
        except (OSError, ValueError, AttributeError):
            seat = None
        if seat in seats:
            return seat
    seat = os.environ.get("LASTWAR_SEAT")
    return seat if seat in seats else None


# --- write scopes ---------------------------------------------------------------------------------------------------

def scope_pattern(scope: str) -> re.Pattern | None:
    """A TEAM.yaml scope as a pattern over repository-relative paths.

    The first word is the path; what follows it ('by proposal', 'code') is a note. A trailing slash is a folder and everything
    under it; `*` is one path segment; a literal date segment (`_records_/2026-11-22/`) is any day, because the records folder
    is one folder a day."""
    word = scope.strip().split()[0] if scope.strip() else ""
    if not word:
        return None
    folder = word.endswith("/")
    parts = [("[^/]+" if (p == "*" or DATE_SEGMENT.match(p)) else re.escape(p)) for p in word.rstrip("/").split("/")]
    return re.compile("^" + "/".join(parts) + ("/.*" if folder else "$"))


def scope_length(scope: str) -> int:
    return len(scope.strip().split()[0].rstrip("/")) if scope.strip() else 0


def in_write_scope(rel: str, include: list[str], exclude: list[str]) -> tuple[bool, str]:
    """(allowed, matched scope). The longest scope that matches wins, an exclusion beats an inclusion of the same length, and a
    path no scope matches is outside the seat's write scope."""
    best = None
    for kind, scopes in (("include", include), ("exclude", exclude)):
        for scope in scopes:
            pat = scope_pattern(scope)
            if pat and pat.match(rel):
                rank = (scope_length(scope), kind == "exclude")
                if best is None or rank > best[0]:
                    best = (rank, kind, scope)
    if best is None:
        return False, ""
    return best[1] == "include", best[2]


# --- the device token -----------------------------------------------------------------------------------------------

def shared_queue_dir(repo: Path):
    """The main checkout's _queue_ folder when `repo` is a linked worktree of a repository whose main checkout holds one, else None.

    queue.py keeps the device token there (its _shared_token_home), so every worktree of the repository sees the same lease; the
    seats work in a worktree, and a hook that looked only under its own root never saw the token the operator had just taken.
    """
    try:
        out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-common-dir"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    common = out.stdout.strip() if out.returncode == 0 else ""
    if not common:
        return None
    common = Path(os.path.normpath(common if os.path.isabs(common) else str(Path(repo) / common)))
    queue = common.parent / "_queue_"
    return queue if common.name == ".git" and queue.is_dir() else None


def read_token(repo: Path) -> dict:
    """The fields of _queue_/claimed/device-token.md (queue.py token-acquire), or {} when no token is held. A repository with a
    main checkout is read there, not in the worktree, so a stale copy in a worktree is never trusted."""
    queue = shared_queue_dir(repo) or (repo / "_queue_")
    try:
        text = (queue / "claimed" / "device-token.md").read_text(encoding="utf-8")
    except OSError:
        return {}
    fields = {}
    for line in text.splitlines()[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^(\w+):\s*(.*?)\s*$", line)
        if m:
            fields[m.group(1)] = m.group(2)
    return fields


def parse_iso(text: str):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def lease_live(fields: dict) -> bool:
    until = parse_iso(fields.get("lease_until", ""))
    return bool(until and until.tzinfo and until > datetime.now(timezone.utc))


def holder_matches(fields: dict, seat: str | None, session_id: str) -> bool:
    """The lease belongs to this session: claimed_by names its seat, its session id or session-<id>."""
    holder = fields.get("claimed_by", "")
    names = {session_id, f"session-{session_id}"} | ({seat} if seat else set())
    return bool(holder) and holder in names


# --- hook answers ---------------------------------------------------------------------------------------------------

def deny(reason: str) -> None:
    """A PreToolUse refusal: the tool call does not run and the model sees the reason."""
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))


def option(argv, flag: str) -> str | None:
    if flag in argv:
        at = argv.index(flag)
        return argv[at + 1] if at + 1 < len(argv) else None
    return None
