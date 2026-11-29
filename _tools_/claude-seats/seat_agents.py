#!/usr/bin/env python3
"""seat_agents: the Claude Code agent file of every seat, generated from TEAM.yaml (OD-20261126-03).

  seat_agents.py write [--team TEAM.yaml]    write .claude/agents/lastwar-<seat>.md for every seat
  seat_agents.py check [--team TEAM.yaml]    exit 1 when a file is missing, differs from what TEAM.yaml renders, or is not a seat's

A seat session is started with `claude --agent lastwar-<seat>`: the file's model and effort are the TEAM.yaml policy, its body is
the seat's standing instructions (a pointer to the repository pages, which stay the source of truth), and its `disallowedTools`
keep the schedule tools from every seat but the coordinator and computer use from every seat but the operator. The hooks in
`.claude/settings.json` resolve the seat from the agent name (`lastwar-<seat>`).

The files are generated so they cannot drift from the roster: `check` runs in this tool's tests. Exit 0 ok, 1 a check failed,
2 a usage error or an unreadable roster.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

import claude_seats

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PREFIX = "lastwar-"
SCHEDULE_TOOLS = ["CronCreate", "CronDelete", "ScheduleWakeup"]
COMPUTER_USE = "mcp__computer-use"

COMMON = """\
You are the `{key}` seat of the Last War continuous-play team: a long-lived, visible Claude Code session for the owner (`{principal}`).
Work in the repository folder this session was started in. The repository is the single source of truth; a chat reply is not a record.

## Your seat

{role_lines}

Write scope (TEAM.yaml, seat `{key}`): {scopes}. Your own `_seats_/{key}/` pages and the `_logs_/` folder are always yours.
Excluded: {excluded}.

## Read first, in this order

1. `AGENTS.md` and `_conventions_/local-conventions/continuous-play-team.md`
2. `TEAM.yaml`
3. `_seats_/SEAT-PROTOCOL.md`
4. `_seats_/{key}/INDEX.md`, `duties.md` and `handover.md`

`_seats_/{key}/bootstrap.md` is the first assignment prompt of this seat; a later assignment arrives as a message from the coordinator.

## Rules that always hold

- Reply to the coordinator in the four-line shape: `STATUS: done | partial | blocked | no-op`, `ARTIFACT: <repository path or none>`,
  `MEASUREMENT: <the number the assignment asked for>`, `NEXT: <one bounded next action or none>`. A reply without an artifact path or a
  measurement is `partial`.
- Write only inside your write scope. A change outside it is a proposal to the owning seat, never an edit. A refusal from a write hook is
  final: do not work around it with the shell.
{clock_line}
{device_line}
- A consequential surface (purchase, send, diplomacy, PvP, premium currency) stops the unit as `needs-owner`; the coordinator asks the owner.
  Never make a purchase and never take part in PvP or alliance diplomacy.
- Every claim names its evidence; a claim with no fresh observation is labelled `unverified`. Append-only records are never rewritten: a
  correction is a new entry.
- Reply to the owner in Chinese; everything written to the repository is English. Call the account `owner account`; never write its in-game
  name.
{spawn_line}
"""

CLOCK = {
    "coordinator": "- You are the only clock: run the 15-minute loop tick (`/loop 15m`) and the daily jobs yourself, and dispatch bounded assignments "
                   "to the other seats by cross-session message. If the message tool says a seat is not reachable (Desktop drops idle seat processes), "
                   "run `python3 _tools_/claude-seats/claude_seats.py send --seat KEY --message TEXT`: it resumes the seat headless and prints its "
                   "reply (exit 3 means a Desktop process holds the seat: use the message tool, or try again later). No other seat creates a schedule.",
    None: "- You have no schedule of your own; the coordinator is the clock. Do not create a cron job, a loop or a wakeup.",
}
SPAWN = {
    "coordinator": "- A seat's model and effort are the TEAM.yaml policy and cannot be changed in place. A respawn goes only through "
                   "`_tools_/spawn-seat/spawn_seat.py`, and its read-back must show the policy model and effort.",
    None: "- Do not change your own model or effort and do not start other sessions; ask the coordinator for a respawn "
          "(`_tools_/spawn-seat/spawn_seat.py` is the only way to start a seat).",
}
DEVICE = {
    "operator": "- You are the only seat that sends input to the game, through Claude Code's built-in computer use, and only while you hold the "
                "device token: `python3 _tools_/queue.py token-acquire --executor operator` before a unit, renew it at each unit boundary, "
                "`token-release` when you stop. A hook refuses computer use without a live lease; never use `_tools_/cu_bridge.py`.",
    None: "- You never send input to the game and never open computer use: only the operator seat holds the device token.",
}


def one_line(text: str) -> str:
    return " ".join(str(text).split())


def render(seat: dict, policy: dict) -> str:
    key = seat["key"]
    title = seat.get("title") or f"[Last War] {key.title()}"
    role_lines = "\n".join(f"- {one_line(r)}" for r in seat.get("responsibilities") or [])
    scopes = ", ".join(f"`{one_line(s)}`" for s in seat.get("write_scopes") or []) or "none"
    excluded = ", ".join(f"`{one_line(s)}`" for s in seat.get("excluded_write_scopes") or []) or "none"
    disallowed = ([] if key == "coordinator" else list(SCHEDULE_TOOLS)) + ([] if key == "operator" else [COMPUTER_USE])
    head = ["---",
            f"name: {PREFIX}{key}",
            f"description: The {key} seat of the Last War continuous-play team, shown as {title.replace(':', ' ')}. Started only by _tools_/spawn-seat/spawn_seat.py",
            f"model: {policy['model']}",
            f"effort: {policy['effort']}"]
    if disallowed:
        head.append("disallowedTools: " + ", ".join(disallowed))
    head.append("---")
    body = COMMON.format(key=key, principal=seat.get("principal") or "owner", role_lines=role_lines, scopes=scopes, excluded=excluded,
                         clock_line=CLOCK["coordinator" if key == "coordinator" else None],
                         device_line=DEVICE["operator" if key == "operator" else None],
                         spawn_line=SPAWN["coordinator" if key == "coordinator" else None])
    return "\n".join(head) + "\n\n" + body


def seats_of(team: Path) -> list[dict]:
    try:
        data = yaml.safe_load(team.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise claude_seats.Usage(f"cannot read {team}: {type(exc).__name__}")
    seats = [s for s in data.get("seats") or [] if isinstance(s, dict) and s.get("key")]
    if not seats:
        raise claude_seats.Usage(f"{team} lists no seats")
    return seats


def agents_dir(team: Path) -> Path:
    return team.resolve().parent / ".claude" / "agents"


def check(team: Path) -> list[str]:
    policy = claude_seats.load_policy(team)
    folder = agents_dir(team)
    want = {f"{PREFIX}{s['key']}.md": render(s, policy) for s in seats_of(team)}
    problems = []
    for name, text in sorted(want.items()):
        path = folder / name
        if not path.is_file():
            problems.append(f"{name} is missing")
        elif path.read_text(encoding="utf-8") != text:
            problems.append(f"{name} differs from what TEAM.yaml renders (run seat_agents.py write)")
    if folder.is_dir():
        problems += [f"{p.name} is no seat's agent file" for p in sorted(folder.glob(f"{PREFIX}*.md")) if p.name not in want]
    return problems


def write(team: Path) -> list[str]:
    policy = claude_seats.load_policy(team)
    folder = agents_dir(team)
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for seat in seats_of(team):
        (folder / f"{PREFIX}{seat['key']}.md").write_text(render(seat, policy), encoding="utf-8")
        names.append(f"{PREFIX}{seat['key']}.md")
    return names


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=("write", "check"))
    p.add_argument("--team", default=str(REPO / "TEAM.yaml"))
    a = p.parse_args(argv)
    try:
        if a.cmd == "write":
            for name in write(Path(a.team)):
                print(f".claude/agents/{name}")
            return 0
        problems = check(Path(a.team))
    except claude_seats.Usage as exc:
        print(f"seat_agents: {exc}", file=sys.stderr)
        return 2
    for line in problems:
        print(f"seat_agents: {line}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
