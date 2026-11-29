---
title: Spawn Seat
created: 2026-11-23T09:18:27Z
modified: 2026-11-29T19:10:00Z
version: 1.4.0
description: spawn_seat.py, the only way to spawn a roster seat, with the model fixed from TEAM.yaml and read back
---

# Spawn seat

Owner orders 2026-11-23, 2026-11-25 and 2026-11-26: every seat runs the model at the effort in `TEAM.yaml` (Claude Haiku 5.5 at xhigh since 11-26; Claude Sonnet 5.5 before). `session-relay spawn` defaults to claude-opus-5-5, so a bare
spawn brought the operator up on the wrong model. A seat is spawned ONLY with this command; a bare `session-relay spawn` for a
seat is forbidden.

`python3 _tools_/spawn-seat/spawn_seat.py --title TITLE [--prompt-file F] [--goal-file F] [--workspace DIR] [--dry-run]`

It reads `coordination.execution.approved_model`, `approved_effort` and `approved_provider` from `TEAM.yaml` (yaml.safe_load) and
passes them to the relay's spawn; there is no `--model`, `--effort` or `--provider`. Then it READS THE MODEL BACK with
`inspect`; if it differs and the seat is idle it runs `session/selectModel` once and reads again; if it still differs, a spawn
step failed or the model cannot be read, it FAILS LOUDLY (exit 1, message on stderr, the session id still printed). A running
seat cannot be changed, so `model_guard.py --apply` corrects it later. Success prints the session id and the read-back model,
nothing else: no token, cookie, URL or relay output. Exit 0 verified, 1 not verified, 2 policy or argument unusable.

Under TEAM.yaml `coordination.execution.harness: claude-code` (OD-20261126-03) the seat is a long-lived session the owner sees in the
Desktop app: `python3 _tools_/spawn-seat/spawn_seat.py --title "[Last War] Scribe" [--seat scribe] [--prompt-file F] [--shadow] [--no-desktop]`
(the seat is the roster seat with that title unless `--seat` names it; the prompt is the seat's `bootstrap.md` unless `--prompt-file`).
Through [claude-seats](../claude-seats/INDEX.md) it (1) checks the committed `.claude/settings.json` and the seat's
`.claude/agents/lastwar-<seat>.md` against the policy, and starts nothing on a mismatch; (2) runs the seat's first turn,
`claude -p --session-id <uuid> --agent lastwar-<seat> --name TITLE --model M --effort E`; (3) READS THE MODEL AND EFFORT BACK from the
transcript, and on a difference fails loudly without opening it (nothing can switch a Claude Code session from outside); (4) hands
the session to the Desktop app with `claude --desktop --resume <uuid>`. Exit 3 means verified but not opened in the Desktop app: run
the printed `claude --desktop --resume` command. `--shadow` (phase 2) puts the seat in shadow mode before its first turn and puts a read-only
preamble ahead of the prompt: the hooks then refuse its writes and schedules until `claude_seats.py shadow off SEAT`. The Desktop handoff runs in a
pseudo-terminal, since `claude --desktop` refuses redirected output. Tests use `fake_claude.py` in claude-seats.

Tests use `fake_relay.py` (`SESSION_RELAY_MODULE`): `python3 -m unittest discover -s _tools_/spawn-seat`.
