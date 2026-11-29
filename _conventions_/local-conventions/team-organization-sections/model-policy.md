---
title: Model policy
created: 2026-11-23T09:04:37Z
modified: 2026-11-26T20:40:00Z
version: 0.4.0
sequence: 12
description: Owner decision, 2026-11-26 - every DSH session under /Users/zhenchen/zachmesh/lastwar runs Claude Haiku 5.5 at xHigh
---
### Model policy

Owner request, 2026-11-26 20:22Z (OD-20261126-03): every DSH session under
`/Users/zhenchen/zachmesh/lastwar` runs **Claude Haiku 5.5** (`claude-haiku-5-5`, provider `meta-claude`) at **xHigh**
(`reasoningEffort: xhigh`), and the agent on that model takes ownership of every seat in `TEAM.yaml`. The owner stays the
principal of each seat and of the steward.
- History: Claude Sonnet 5.5 from the owner decision of 2026-11-22 20:22 PT, at xHigh until the owner's request of
  2026-11-25 05:05Z, then High until 2026-11-26.
- Applied through `session/selectModel`; `session-relay inspect` reports `model=claude-haiku-5-5/xhigh`. The guard reads
  `approved_model: claude-haiku-5-5` and `approved_effort: xhigh` from `TEAM.yaml`, fixes idle seats with `--apply` and
  retries running ones at the next tick, so no seat needs a manual respawn.
- Child (subagent) sessions are refused by the host (`session/agent-busy`; 58 on 2026-11-25): they are finished and
  stay as they are.
- A running session picks the new model up at its next turn.
- The computer-use run model is a separate setting (`--model` on
  `cu_bridge.py start`, now `claude-gateway/claude-haiku-5-5` for routine runs). Claude Haiku 5.5 supports
  computer use through the `computer_toolset_20260801` toolset. If the gateway does not serve that model id, or routine runs
  regress, keep the previous `claude-gateway/claude-sonnet-5-5` for computer-use runs only and record why.

The gate supplies the cookie; no seat reads the DSH launch token.

### Persistence (OD-20261123-16, 2026-11-23)

The operator's respawn at 09:07Z came up on the host default, `claude-opus-5-5`, because a bare `session-relay spawn` keeps it. The owner ordered the policy to persist. Three layers hold it:

1. `_tools_/spawn-seat/spawn_seat.py` is the only way to spawn a seat. It passes the `TEAM.yaml` keys `coordination.execution.approved_model`, `approved_effort` and `approved_provider`, reads the model back with `inspect`, corrects an idle seat once, and fails loudly (exit 1) on a difference.
2. `_tools_/model-guard/model_guard.py` compares every roster seat with the policy, fixes idle seats with `--apply`, retries running ones at the next tick, and prints nothing at zero drift. The coordinator runs it in its tick and Steer A hourly.
3. This section, the record OD-20261123-16 and the three keys.

Respawn checklist:

1. `python3 _tools_/spawn-seat/spawn_seat.py --title "<seat title>" --prompt-file <bootstrap>`; never a bare spawn.
2. The printed read-back must be `claude-haiku-5-5/xhigh`; exit 1 means stop and tell the coordinator.
3. Confirm with `session-relay inspect`: `model=claude-haiku-5-5/xhigh`.
4. A running seat that drifts is left to `model_guard.py --apply`.

Under `harness: claude-code` (the [Claude Code migration](entry-20261126-01.md)) the committed `.claude/settings.json`
holds `model` and `effortLevel`, `spawn_seat.py` passes `--model` and `--effort`, and steps 2 and 3 read
`claude_seats.py inspect --session <id>`: `model=claude-haiku-5-5/xhigh`. A drifted seat is fixed inside it (`/model`) or respawned.

TEAM.yaml lists ten seats and the steward, eleven sessions in all, and the guard checks every one.
