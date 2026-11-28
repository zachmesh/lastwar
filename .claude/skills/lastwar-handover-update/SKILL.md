---
name: lastwar-handover-update
description: Update a Last War seat's handover page before a respawn, a compaction or the end of a shift. Use when the context meter nears 88 percent or the coordinator asks for a handover.
---

# Handover update

Your handover is `_seats_/<seat>/handover.md` (always inside your write scope). A replacement session starts from it, so it holds the live state and nothing historical.

1. Read the meter: `python3 _tools_/claude-seats/claude_seats.py inspect --session session-<your uuid from TEAM.yaml> --json` gives `context.projectedTokens` against `context.contextWindow` and `turns`. Respawn at 88 percent of the window or after a failed compaction.
2. Edit the page in place. Keep the shape: a line `Updated <UTC time> (meter <percent> percent, <turns> turns).`, the holder line, `## Open branches and follow-ups`, `## Standing orders`, `## Lessons`.
3. Put in it what a stranger needs to continue: open branches (checked by content, not by hash), follow-ups with their trigger, standing orders still in force. Remove what is done.
4. Move `modified` to now and bump `version` in the frontmatter. No value contains a colon.
5. Tell the coordinator in the four-line reply; a respawn goes only through `_tools_/spawn-seat/spawn_seat.py`.
