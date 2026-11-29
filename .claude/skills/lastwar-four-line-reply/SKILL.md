---
name: lastwar-four-line-reply
description: Shape a seat's reply to the coordinator as the four-line STATUS, ARTIFACT, MEASUREMENT, NEXT reply. Use whenever a Last War seat finishes, stops or blocks on an assignment.
---

# Four-line reply

A seat's reply to the coordinator is exactly four lines, in this order (`_seats_/SEAT-PROTOCOL.md`, Reply shape):

```
STATUS: done | partial | blocked | no-op
ARTIFACT: <repository path or none>
MEASUREMENT: <the number the assignment asked for>
NEXT: <one bounded next action or none>
```

- Write the files first, then reply; the reply points at them. A chat reply is not a record.
- No artifact path or no measurement makes the reply `partial`, never `done`.
- `blocked` names the one thing that blocks you in NEXT. A consequential surface (purchase, send, diplomacy, PvP, premium currency) is `blocked` with `needs-owner` in NEXT; the coordinator asks the owner.
- Keep it short: four lines. Detail belongs in the artifact.
- When the assignment is met, stop. Do not expand the scope.
