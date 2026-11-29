---
name: lastwar-device-token
description: Take, renew and release the Last War device token that lets the operator seat use computer use on the game. Use before and after every operator unit.
---

# Device token

Only the operator seat sends input to the game, and only while it holds the device token (`_queue_/claimed/device-token.md`). A hook refuses every computer-use call without a live lease held by this session.

```
python3 _tools_/queue.py token-acquire --executor operator [--lease-minutes N]   # N from 1 to 60, default 15
python3 _tools_/queue.py token-release --executor operator
```

- Acquire before the first unit; a second acquire by the same executor renews the lease, so renew at every unit boundary. A unit is capped at 15 minutes.
- A lease held by another executor is refused until it ends. Do not wait it out with computer use: report `blocked` to the coordinator.
- Release when you stop. An expired lease is a refusal at the tool, not a warning.
- Computer use means Claude Code's built-in tool; `_tools_/cu_bridge.py` belongs to the old DSH team and is denied here.
