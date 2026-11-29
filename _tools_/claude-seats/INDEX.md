---
title: Claude Seats
created: 2026-11-26T21:30:00Z
modified: 2026-11-29T19:55:00Z
version: 0.6.0
description: claude_seats.py, the Claude Code desktop counterpart of the DSH session relay - start a seat, list sessions, read a seat's real model and effort from its transcript, check the committed settings
---

# Claude seats

Owner request 2026-11-26 (OD-20261126-03): the team moves from DSH to visible Claude Code desktop sessions on Claude Haiku 5.5
at xhigh. This tool is what the seat tools use once TEAM.yaml `coordination.execution.harness` is `claude-code`; the plan is
in [the migration entries](../../_conventions_/local-conventions/team-organization-sections/entry-20261126-01.md).

| Command | Does | Exit |
|---|---|---|
| `list [--json]` | sessions Claude Code reports (`claude agents --json`: id, name, folder, status) | 0, 2 |
| `inspect --session ID [--json]` | listed, status, turns, and the model and effort of the seat's last turn, read from `~/.claude/projects/<folder slug>/<uuid>.jsonl`; `--runtime` is ignored so a session-relay caller can point here | 0 read, 1 no turn yet, 2 usage |
| `settings-check [--team TEAM.yaml]` | the committed `.claude/settings.json` `model` and `effortLevel` against the policy | 0, 1 |
| `shadow list\|on SEAT..\|off [SEAT..]` | seats in shadow mode (`<state>/shadow.json`): the [hooks](../claude-hooks/INDEX.md) refuse their writes and schedules; `off` alone lifts every seat | 0, 2 |
| `send --seat KEY --message TEXT [--session ID] [--json]` | one assignment to a seat no Desktop process holds: resumes its session headless (`-p --resume <uuid> --agent lastwar-<seat>`, policy model and effort) and prints the reply. A seat `claude agents` lists is never resumed (two writers): `live` means use the message tool, `busy` means later | 0 replied, 1 failed, 2 usage, 3 not sent |

`spawn()` runs a seat's first turn, `claude -p --session-id <uuid> --agent lastwar-<seat> --name <title> --model <policy> --effort <policy>
--permission-mode <mode> <bootstrap>` (`bypassPermissions`; `auto` for the operator and a shadow seat), in the repository folder, so the session id is known up front. `open_in_desktop()` then runs
`claude --desktop --resume <uuid>` detached in a pseudo-terminal (it refuses redirected output; exit 0, a non-zero exit with its first words, or
still running after the wait). Only
[spawn-seat](../spawn-seat/INDEX.md) calls them. Both run the `claude` process without `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` in its
environment (a set key beats the login in `-p` and would bill an API account); `CLAUDE_SEATS_KEEP_API_KEY=1` keeps them. Before the first turn, `spawn()` asks `claude auth status` and stops with "not signed in" when it says loggedIn false (an expired sign-in
makes `-p` exit 1 before a session exists); a failed first turn reports the first words claude printed, never the prompt. A Claude Code session's model cannot be changed from outside, so
[model-guard](../model-guard/INDEX.md) reports drift and never fixes it there.

`seat_agents.py write|check` generates `.claude/agents/lastwar-<seat>.md` for every seat from TEAM.yaml: the policy model and effort, the
seat's responsibilities and write scope, the read order and the standing rules, and `disallowedTools` (no schedule tools except the
coordinator, no computer use except the operator). `check` fails on a missing, edited or extra file, so the files cannot drift from the
roster; the [hooks](../claude-hooks/INDEX.md) find the seat from the agent name.

Tests use `fake_claude.py` (`CLAUDE_BIN`, `CLAUDE_PROJECTS_DIR`): `python3 -m unittest discover -s _tools_/claude-seats`.
They also check that the committed settings equal the live TEAM.yaml policy.
