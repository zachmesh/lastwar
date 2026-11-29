---
title: Team Organization
created: 2026-11-23T04:03:00Z
modified: 2026-11-29T23:45:00Z
level: L2
version: 0.8.0
description: How the eight top-level DSH seats of the Last War team are organized - roles, cadence, communication contract, failure playbooks, migration and acceptance
status: unverified
grounded_in:
  - source: owner request 2026-11-22 to organize the team and establish UI-visible DSH sessions
  - source: TEAM.yaml 0.3.0 with the six top-level seats created at 2026-11-23T04:01Z
  - source: continuous-play-team.md 0.1.0 and the reflection session-team v3 convention
---

# Team Organization

How the eight top-level DSH seats of the Last War team are organized - roles, cadence, communication contract, failure playbooks, migration and acceptance. This register stays at this path as an entry page; its text was split verbatim into 18 articles in [team-organization-sections](team-organization-sections/INDEX.md), unchanged and in reading order.

## Adding an entry

Add one small article file `team-organization-sections/<entry-id>.md`, named by an entry id that starts with letters (for example `entry-20261123-01.md`), with the frontmatter fields title, created, modified, version and description, then add one line for it at the end of this page: `- [Title](team-organization-sections/entry-20261123-01.md) one sentence`. Never edit an existing article.

## Changelog

- 0.3.0, 2026-11-23 - Re-split verbatim into articles of 300 words or fewer (split_doc.py with a 300-word limit); --check EQUAL, sha256 ff6dec806fa1; the 0.2.0 split is in git history.
- 0.4.0, 2026-11-23 - Model policy article extended with the persistence layers and a respawn checklist (OD-20261123-16).
- 0.5.0, 2026-11-26 - The Claude Code migration entries and their inventory added (OD-20261126-03).
- 0.6.0, 2026-11-28 - Entries 4 and 5 added: the approved mapping and the config layer (OD-20261126-03).
- 0.8.0, 2026-11-29 - Entry 7 added: the cutover (OD-20261126-03).

## Articles

- [Team organization](team-organization-sections/team-organization.md)
- [1. Principles](team-organization-sections/1-principles.md) - 1-principles
- [2. Roster](team-organization-sections/2-roster.md) - 2-roster
- [The Steward and the Coordinator](team-organization-sections/the-steward-and.md) - the-steward-and
- [Seat briefs part 1](team-organization-sections/seat-briefs-p1.md) - seat-briefs
- [Seat briefs part 2](team-organization-sections/seat-briefs-p2.md) - seat-briefs
- [3. The clock and 2 more](team-organization-sections/3-the-clock.md) - 3-the-clock, 4-assignment-and, 5-work-priority
- [6. Measurement and review and 1 more](team-organization-sections/6-measurement-and.md) - 6-measurement-and, 7-failure-playbooks
- [The game is not frontmost](team-organization-sections/the-game-is.md) - the-game-is
- [App approval and 5 more](team-organization-sections/app-approval.md) - app-approval, control-lock, stale-tool, queue-debt, session-death, mac-load
- [8. Migration from child sessions](team-organization-sections/8-migration-from.md) - 8-migration-from
- [Model policy](team-organization-sections/model-policy.md) - model-policy
- [9. Capacity and resource budget and 1 more](team-organization-sections/9-capacity-and.md) - 9-capacity-and, 10-governance-and
- [11. Acceptance](team-organization-sections/11-acceptance.md) - 11-acceptance
- [12. Open owner decisions](team-organization-sections/12-open-owner.md) - 12-open-owner
- [13. The project board part 1](team-organization-sections/13-the-project-p1.md) - 13-the-project
- [13. The project board part 2](team-organization-sections/13-the-project-p2.md) - 13-the-project
- [Changelog and 1 more](team-organization-sections/changelog-section.md) - changelog-section, read-next
- [Claude Code migration 1](team-organization-sections/entry-20261126-01.md) goal and the map from each DSH service to Claude Code desktop (OD-20261126-03)
- [Claude Code migration 2](team-organization-sections/entry-20261126-02.md) pilot gates G1 to G6, shadow, the one-commit cutover and the stand-down
- [Claude Code migration 3](team-organization-sections/entry-20261126-03.md) risks, checks and what stays on DSH; the [inventory](team-organization-sections/entry-20261126-inventory.csv) of every touchpoint
- [Claude Code migration 4](team-organization-sections/entry-20261126-04.md) the approved mapping: Desktop route, built-in computer use, hooks, the order of work
- [Claude Code migration 5](team-organization-sections/entry-20261126-05.md) the config layer landed and what only the pilot can prove
- [Claude Code migration 6](team-organization-sections/entry-20261126-06.md) the scribe pilot, shadow mode and the watchdog
- [Claude Code migration 7](team-organization-sections/entry-20261126-07.md) the cutover: gates, seat sessions, what is left
