---
title: Claude Watchdog
created: 2026-11-29T19:10:00Z
modified: 2026-11-29T19:10:00Z
version: 0.1.0
description: watchdog.py, the report-only check of every seat's heartbeat, session, model and effort, shadow state and hook ledgers under the Claude Code harness
---

# Claude watchdog

Owner order 2026-11-26 (OD-20261126-03): the team runs as Claude Code sessions on Haiku 5.5 at xhigh, and Steer A's watchdog becomes a
check of what Claude Code and the [hooks](../claude-hooks/INDEX.md) already record. `watchdog.py` is that check; it is deterministic and
report-only: it restarts nothing, messages nobody and changes only its own report.

`python3 _tools_/claude-watchdog/watchdog.py [--team TEAM.yaml] [--quiet-minutes 45] [--window-hours 24] [--json] [--no-write]`

| Looks at | Result |
|---|---|
| a seat's heartbeat (`~/.claude/lastwar/heartbeat/<seat>.json`) | never started: info; last turn failed, waiting 10 minutes on a prompt, or started and silent for `--quiet-minutes`: attention; idle is fine |
| the coordinator, under `harness: claude-code` and not in shadow mode | idle for 30 minutes: attention (the loop clock may be down) |
| the heartbeat's session in `claude agents --json`, and the model and effort on its transcript | not listed: info; drift or no readable turn: attention |
| shadow mode (`claude_seats.py shadow list`) | the writes and schedules the guards refused a shadow seat: info |
| `claude auth status` | signed out: attention (nothing can start) |
| the hook ledgers in the last `--window-hours` | refused writes and computer-use refusals: info; a guard `error` row: attention |

Output is one line (`nothing needs attention` or `attention: <seats>`) and a row per seat, or the whole report with `--json`; it holds seat
keys, session id prefixes, model names, counts and short reasons, never prompt text. It also writes `<state>/watchdog/report.json` and one
row of `history.jsonl` (`--no-write` skips both). Exit 0 nothing needs attention, 1 something does, 2 the roster or policy is unreadable.

A Desktop scheduled task runs it every 30 minutes, and the model there reads the report and acts only on attention. A LaunchAgent that
runs it and writes the exit code is the backstop when the Desktop app is down. Both are the owner's to approve as standing
configuration; until the cutover it only reports. Tests use `fake_claude.py` from [claude-seats](../claude-seats/INDEX.md):
`python3 -m unittest discover -s _tools_/claude-watchdog`.
