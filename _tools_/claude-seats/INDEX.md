---
title: Claude Seats
created: 2026-11-26T21:30:00Z
modified: 2026-11-26T21:30:00Z
version: 0.1.0
description: claude_seats.py, the Claude Code desktop counterpart of the DSH session relay - start a seat, list sessions, read a seat's real model and effort from its transcript, check the committed settings
---

# Claude seats

Owner request 2026-11-26 (OD-20261126-03): the team moves from DSH to visible Claude Code desktop sessions on Claude Haiku 5.5
at xhigh. This tool is what the seat tools use once TEAM.yaml `coordination.execution.harness` is `claude-code`; the plan is
in [the migration entries](../../_conventions_/local-conventions/team-organization-sections/entry-20261126-01.md).

| Command | Does | Exit |
|---|---|---|
| `list [--json]` | sessions Claude Code reports (`claude agents --json --all`: id, name, folder, status) | 0, 2 |
| `inspect --session ID [--json]` | listed, status, turns, and the model and effort of the seat's last turn, read from `~/.claude/projects/<folder slug>/<uuid>.jsonl`; `--runtime` is ignored so a session-relay caller can point here | 0 read, 1 no turn yet, 2 usage |
| `settings-check [--team TEAM.yaml]` | the committed `.claude/settings.json` `model` and `effortLevel` against the policy | 0, 1 |

`spawn()` starts `claude --bg --name <title> --model <policy> --effort <policy> --session-id <uuid> --permission-mode auto`
in the repository folder; only [spawn-seat](../spawn-seat/INDEX.md) calls it. A Claude Code session's model cannot be changed
from outside, so [model-guard](../model-guard/INDEX.md) reports drift and never fixes it there.

Tests use `fake_claude.py` (`CLAUDE_BIN`, `CLAUDE_PROJECTS_DIR`): `python3 -m unittest discover -s _tools_/claude-seats`.
They also check that the committed settings equal the live TEAM.yaml policy.
