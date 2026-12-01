"""Tests for the Claude Code hooks (OD-20261126-03): the write-scope guard, the computer-use guard and the heartbeat, run as the
subprocesses Claude Code starts, against a temporary repository root and state folder. Nothing real is touched.

Run: python3 -m unittest discover -s _tools_/claude-hooks
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
import hook_common as hc  # noqa: E402

SID = "11111111-2222-4333-8444-555555555555"
OTHER = "99999999-2222-4333-8444-555555555555"
TEAM = """seats:
  - key: scribe
    write_scopes:
      - _activities_/
      - _knowledge_/
    excluded_write_scopes:
      - _queue_/
      - _records_/
  - key: planner
    write_scopes:
      - _queue_/inbox/
      - _tools_/state/
      - _records_/2026-11-22/queue-planning/
    excluded_write_scopes:
      - _tools_/ code
  - key: toolsmith
    write_scopes:
      - _tools_/
    excluded_write_scopes:
      - _queue_/
      - _records_/
  - key: strategist
    write_scopes:
      - _records_/*/strategy/
    excluded_write_scopes:
      - _tools_/
  - key: operator
    write_scopes:
      - _queue_/claimed/
      - _records_/2026-11-22/
    excluded_write_scopes: []
"""


def stamp(minutes):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="claude-hooks-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        (self.repo / "_queue_" / "claimed").mkdir(parents=True)
        (self.repo / "TEAM.yaml").write_text(TEAM)
        self.state = self.tmp / "state"

    def run_hook(self, script, payload, *args, **env):
        e = dict(os.environ, LASTWAR_ROOT=str(self.repo), LASTWAR_STATE_DIR=str(self.state))
        e.pop("LASTWAR_SEAT", None)
        e.update(env)
        return subprocess.run([sys.executable, "-B", str(HERE / script), *args], input=json.dumps(payload), capture_output=True,
                              text=True, env=e)

    def write(self, rel, seat="scribe", tool="Write", **env):
        payload = {"session_id": SID, "cwd": str(self.repo), "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": {"file_path": str(self.repo / rel) if not rel.startswith("/") else rel},
                   "agent_type": f"lastwar-{seat}" if seat else None}
        return self.run_hook("write_scope_guard.py", payload, **env)

    def denied(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        if not r.stdout.strip():
            return None
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual((out["hookEventName"], out["permissionDecision"]), ("PreToolUse", "deny"))
        return out["permissionDecisionReason"]

    def ledger(self, name):
        path = self.state / name
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


class WriteScope(Case):
    def test_a_write_inside_the_scope_runs(self):
        for seat, rel in (("scribe", "_activities_/x/INDEX.md"), ("scribe", "_knowledge_/a.md"), ("toolsmith", "_tools_/new/x.py"),
                          ("planner", "_queue_/inbox/u.md"), ("planner", "_tools_/state/2026-11-28.json"),
                          ("strategist", "_records_/2026-11-28/strategy/plan.md"),
                          ("operator", "_records_/2026-11-28/play/unit.md"), ("scribe", "_logs_/repo-actions/action-log.jsonl"),
                          ("scribe", "_seats_/scribe/handover.md")):
            self.assertIsNone(self.denied(self.write(rel, seat)), f"{seat} {rel}")

    def test_a_write_outside_the_scope_is_refused_with_the_reason(self):
        for seat, rel in (("scribe", "_records_/2026-11-28/x.md"), ("scribe", "_queue_/inbox/u.md"), ("scribe", "TEAM.yaml"),
                          ("planner", "_tools_/queue.py"), ("toolsmith", "_records_/2026-11-28/x.md"),
                          ("strategist", "_tools_/x.py"), ("strategist", "_records_/2026-11-28/play/x.md"),
                          ("scribe", "_seats_/coach/handover.md")):
            reason = self.denied(self.write(rel, seat))
            self.assertIsNotNone(reason, f"{seat} {rel}")
            self.assertIn(f"the {seat} seat", reason)
            self.assertIn("proposal", reason)

    def test_the_longest_scope_wins_and_an_exclusion_wins_a_tie(self):
        self.assertIsNone(self.denied(self.write("_tools_/state/a.json", "planner")))   # include _tools_/state/ over exclude _tools_/
        self.assertIsNotNone(self.denied(self.write("_tools_/other.py", "planner")))
        self.assertEqual(hc.in_write_scope("a/b.md", ["a/"], ["a/"]), (False, "a/"))

    def test_what_binds_the_seats_is_no_seats_to_edit_not_even_the_toolsmiths(self):
        for rel in (".claude/settings.json", ".claude/agents/lastwar-scribe.md", "_tools_/claude-hooks/write_scope_guard.py"):
            reason = self.denied(self.write(rel, "toolsmith"))
            self.assertIn("binds the seats", reason or "", rel)

    def test_the_state_folder_and_outside_paths(self):
        self.state.mkdir()
        self.assertIn("state folder", self.denied(self.write(str(self.state / "cu-ledger.jsonl"), "operator")) or "")
        self.assertIsNone(self.denied(self.write("/tmp/lastwar-scratch.txt", "scribe")))

    def test_a_dotdot_path_and_a_symlink_cannot_walk_out_of_the_scope(self):
        (self.repo / "_knowledge_").mkdir()
        self.assertIsNotNone(self.denied(self.write("_knowledge_/../_queue_/x.md", "scribe")))
        (self.repo / "_queue_" / "link").symlink_to(self.repo / "_knowledge_")
        self.assertIsNone(self.denied(self.write("_queue_/link/x.md", "scribe")))        # lands in _knowledge_: its own
        (self.repo / "_knowledge_" / "out").symlink_to(self.repo / "_queue_")
        self.assertIsNotNone(self.denied(self.write("_knowledge_/out/x.md", "scribe")))  # lands in _queue_: not its own

    def test_a_session_that_is_no_seat_is_not_held_to_a_scope(self):
        self.assertIsNone(self.denied(self.write("TEAM.yaml", seat=None)))
        self.assertEqual(self.ledger("scope-ledger.jsonl"), [])

    def test_the_seat_is_found_from_the_remembered_session_when_the_payload_has_no_agent_type(self):
        self.assertEqual(self.run_hook("heartbeat.py", {"session_id": SID, "hook_event_name": "SessionStart", "agent_type": "lastwar-scribe",
                                                       "source": "startup"}).returncode, 0)
        self.assertIsNotNone(self.denied(self.write("_records_/2026-11-28/x.md", seat=None)))   # a subagent: no seat of its own
        self.assertIsNone(self.denied(self.write("_activities_/x.md", seat=None)))

    def test_the_other_editing_tools_and_the_ledger(self):
        for tool, field in (("Edit", "file_path"), ("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")):
            payload = {"session_id": SID, "cwd": str(self.repo), "tool_name": tool, "agent_type": "lastwar-scribe",
                       "tool_input": {field: str(self.repo / "_queue_" / "x")}}
            self.assertIsNotNone(self.denied(self.run_hook("write_scope_guard.py", payload)), tool)
        rows = self.ledger("scope-ledger.jsonl")
        self.assertEqual([r["verdict"] for r in rows], ["denied"] * 3)
        self.assertNotIn("tool_input", json.dumps(rows))

    def test_a_seat_in_shadow_mode_may_write_and_schedule_nothing(self):
        self.state.mkdir()
        (self.state / "shadow.json").write_text(json.dumps({"seats": ["scribe"]}))
        for rel in ("_activities_/x.md", "_logs_/repo-actions/action-log.jsonl", "_seats_/scribe/handover.md"):
            self.assertIn("shadow mode", self.denied(self.write(rel, "scribe")) or "", rel)         # even its own folders
        for tool in ("CronCreate", "CronDelete", "ScheduleWakeup"):
            payload = {"session_id": SID, "cwd": str(self.repo), "tool_name": tool, "agent_type": "lastwar-scribe", "tool_input": {}}
            self.assertIn("schedule anything", self.denied(self.run_hook("write_scope_guard.py", payload)) or "", tool)
        self.assertIsNone(self.denied(self.write("_tools_/x.py", "toolsmith")))                  # a seat not in shadow is held to its scope only
        self.assertIsNone(self.denied(self.write("TEAM.yaml", seat=None)))                       # the owner's own session is no seat
        payload = {"session_id": SID, "cwd": str(self.repo), "tool_name": "CronCreate", "agent_type": "lastwar-toolsmith", "tool_input": {}}
        self.assertIsNone(self.denied(self.run_hook("write_scope_guard.py", payload)))           # scheduling is only refused in shadow mode
        rows = self.ledger("scope-ledger.jsonl")
        self.assertEqual([r["verdict"] for r in rows], ["denied"] * 6)

    def test_an_unreadable_shadow_file_means_no_shadow(self):
        self.state.mkdir()
        (self.state / "shadow.json").write_text("not json")
        self.assertIsNone(self.denied(self.write("_activities_/x.md", "scribe")))

    def test_warn_mode_logs_and_lets_the_write_through(self):
        self.assertIsNone(self.denied(self.write("TEAM.yaml", "scribe", LASTWAR_SCOPE_MODE="warn")))
        self.assertEqual(self.ledger("scope-ledger.jsonl")[0]["verdict"], "warned")

    def test_a_broken_roster_or_payload_fails_open_and_is_logged(self):
        (self.repo / "TEAM.yaml").unlink()
        self.assertIsNone(self.denied(self.write("TEAM.yaml", "scribe")))                # no roster: no seat is known
        r = subprocess.run([sys.executable, "-B", str(HERE / "write_scope_guard.py")], input="not json", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))


class ComputerUse(Case):
    def call(self, seat="operator", session=SID, tool="mcp__computer-use__screenshot"):
        payload = {"session_id": session, "cwd": str(self.repo), "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": {"text": "secret typed text"}, "agent_type": f"lastwar-{seat}" if seat else None}
        return self.run_hook("computer_use_guard.py", payload)

    def token(self, holder, minutes=15, **extra):
        body = f"---\nclaimed_by: {holder}\nclaimed_at: {stamp(-1)}\nlease_until: {stamp(minutes)}\n"
        body += "".join(f"{k}: {v}\n" for k, v in extra.items()) + "---\n\n# Device token\n"
        (self.repo / "_queue_" / "claimed" / "device-token.md").write_text(body)

    def test_the_operator_holding_a_live_lease_may_use_it(self):
        for holder in ("operator", SID, f"session-{SID}"):
            self.token(holder)
            self.assertIsNone(self.denied(self.call()), holder)
        self.assertEqual({r["verdict"] for r in self.ledger("cu-ledger.jsonl")}, {"allowed"})

    def test_no_token_an_expired_lease_or_another_holder_is_refused_and_logged(self):
        self.assertIn("token-acquire", self.denied(self.call()))
        self.token("operator", minutes=-5)
        self.assertIn("ended at", self.denied(self.call()))
        self.token("toolsmith")
        self.assertIn("not by this session", self.denied(self.call()))
        self.assertEqual([r["verdict"] for r in self.ledger("cu-ledger.jsonl")], ["refused"] * 3)

    def test_a_second_operator_session_is_refused_while_the_first_holds_the_lease(self):
        self.token(f"session-{SID}")
        self.assertIsNone(self.denied(self.call(session=SID)))
        self.assertIn("not by this session", self.denied(self.call(session=OTHER)))

    def test_no_other_seat_and_no_session_without_a_seat_may_use_it_even_with_a_lease(self):
        self.token("scout")
        self.assertIn("operator seat alone", self.denied(self.call(seat="scout")))
        self.token(SID)
        self.assertIn("no seat", self.denied(self.call(seat=None)))

    def test_the_ledger_holds_no_tool_arguments(self):
        self.token("operator")
        self.call()
        self.assertNotIn("secret", (self.state / "cu-ledger.jsonl").read_text())

    def test_it_fails_closed(self):
        self.token("operator")
        r = subprocess.run([sys.executable, "-B", str(HERE / "computer_use_guard.py")], input="not json", capture_output=True, text=True,
                           env=dict(os.environ, LASTWAR_ROOT=str(self.repo), LASTWAR_STATE_DIR=str(self.state)))
        self.assertIn("deny", r.stdout)
        (self.repo / "TEAM.yaml").unlink()
        self.assertIn("roster", self.denied(self.call()))
        self.token("operator")
        (self.repo / "TEAM.yaml").write_text(TEAM)
        shutil.rmtree(self.state, True)
        self.state.mkdir()
        (self.state / "cu-ledger.jsonl").mkdir()                                          # the ledger cannot be written
        self.assertIn("ledger could not be written", self.denied(self.call()))


class SharedToken(ComputerUse):
    """The seats work in a linked worktree while queue.py keeps the device token in the main checkout: the guard reads it there."""

    def setUp(self):
        super().setUp()
        self.main = self.tmp / "main"
        (self.main / "_queue_" / "claimed").mkdir(parents=True)
        (self.main / "_queue_" / "claimed" / ".gitkeep").write_text("")
        git = ["git", "-C", str(self.main), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "x"],
                     ["worktree", "add", "-q", str(self.tmp / "wt")]):
            subprocess.run(git + args, check=True, capture_output=True)
        shutil.rmtree(self.repo)
        self.repo = self.tmp / "wt"
        (self.repo / "TEAM.yaml").write_text(TEAM)

    def token(self, holder, minutes=15, where="main", **extra):
        root = self.main if where == "main" else self.repo
        body = f"---\nclaimed_by: {holder}\nclaimed_at: {stamp(-1)}\nlease_until: {stamp(minutes)}\n"
        body += "".join(f"{k}: {v}\n" for k, v in extra.items()) + "---\n\n# Device token\n"
        (root / "_queue_" / "claimed").mkdir(parents=True, exist_ok=True)
        (root / "_queue_" / "claimed" / "device-token.md").write_text(body)

    def test_a_token_taken_in_the_main_checkout_is_seen_from_the_worktree(self):
        self.token("operator")
        self.assertIsNone(self.denied(self.call()))

    def test_a_stale_copy_in_the_worktree_is_not_trusted(self):
        self.token("operator", where="worktree")
        self.assertIn("token-acquire", self.denied(self.call()))          # the main checkout holds none
        self.token("operator", minutes=-5)
        self.assertIn("ended at", self.denied(self.call()))               # the main checkout's lease is the one that counts


class Heartbeat(Case):
    def beat(self, event, **extra):
        return self.run_hook("heartbeat.py", {"session_id": SID, "hook_event_name": event, "agent_type": "lastwar-scribe", **extra})

    def test_events_become_the_seats_heartbeat_and_a_row_each(self):
        for event, extra in (("SessionStart", {"source": "startup"}), ("Stop", {}), ("Notification", {"notification_type": "idle_prompt",
                             "message": "Claude needs your permission to use Bash"}), ("StopFailure", {"error_type": "rate_limit"}),
                             ("Stop", {})):
            r = self.beat(event, **extra)
            self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        beat = json.loads((self.state / "heartbeat" / "scribe.json").read_text())
        self.assertEqual((beat["event"], beat["status"], beat["starts"], beat["stops"], beat["failures"]), ("Stop", "idle", 1, 2, 1))
        self.assertEqual(beat["session_id"], SID)
        self.assertTrue(beat["last_stop"])
        rows = self.ledger("events.jsonl")
        self.assertEqual([r["event"] for r in rows], ["SessionStart", "Stop", "Notification", "StopFailure", "Stop"])
        self.assertEqual(rows[2]["detail"], "idle_prompt")
        self.assertEqual(rows[3]["detail"], "rate_limit")
        self.assertNotIn("permission", (self.state / "events.jsonl").read_text())          # a notification message is never kept

    def test_a_session_that_is_no_seat_leaves_no_trace(self):
        r = self.run_hook("heartbeat.py", {"session_id": SID, "hook_event_name": "Stop"})
        self.assertEqual(r.returncode, 0)
        self.assertFalse(self.state.exists())

    def test_it_never_fails_a_seat(self):
        r = subprocess.run([sys.executable, "-B", str(HERE / "heartbeat.py")], input="{{", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.state.parent.joinpath("x").write_text("")
        r = self.run_hook("heartbeat.py", {"session_id": SID, "hook_event_name": "Stop", "agent_type": "lastwar-scribe"},
                          LASTWAR_STATE_DIR=str(self.tmp / "x" / "nested"))                # an unwritable state folder
        self.assertEqual((r.returncode, r.stdout), (0, ""))


class LiveRepository(unittest.TestCase):
    def test_the_real_roster_scopes_behave(self):
        seats = hc.team_seats(REPO)
        self.assertEqual(set(seats), {"coordinator", "operator", "scout", "researcher", "planner", "coach", "toolsmith", "scribe",
                                      "integrator", "strategist"})
        def can(seat, rel):
            return hc.in_write_scope(rel, *seats[seat])[0]
        self.assertTrue(can("scribe", "_activities_/a/b.md"))
        self.assertFalse(can("scribe", "_records_/2026-11-28/x.md"))
        self.assertTrue(can("toolsmith", "_tools_/claude-seats/x.py"))
        self.assertFalse(can("toolsmith", "_queue_/inbox/x.md"))
        self.assertTrue(can("planner", "_tools_/state/2026-11-28.json"))
        self.assertFalse(can("planner", "_tools_/queue.py"))
        self.assertTrue(can("operator", "_records_/2026-11-28/play/x.md"))
        self.assertFalse(can("operator", "_tools_/queue.py"))
        self.assertTrue(can("strategist", "_records_/2026-11-28/strategy/plan.md"))
        self.assertFalse(can("strategist", "_records_/2026-11-28/research/x.md"))
        self.assertTrue(can("integrator", "_records_/2026-11-28/integration/pr.md"))
        self.assertTrue(can("coordinator", "TEAM.yaml"))
        self.assertTrue(can("coordinator", "_seats_/scribe/duties.md"))
        self.assertTrue(can("researcher", "_knowledge_/strategy-playbook/x.md"))

    def test_the_dry_run_answers_for_the_real_roster_without_writing_anything(self):
        def explain(*args):
            env = {k: v for k, v in os.environ.items() if k not in ("LASTWAR_ROOT", "LASTWAR_STATE_DIR")}
            return subprocess.run([sys.executable, "-B", str(HERE / "write_scope_guard.py"), "--explain", *args], capture_output=True,
                                  text=True, env=dict(env, LASTWAR_STATE_DIR="/nonexistent/lastwar-state"))
        r = explain("scribe", "_activities_/a.md", "_logs_/x.jsonl")
        self.assertEqual((r.returncode, r.stdout.count("allow")), (0, 2), r.stdout)
        r = explain("scribe", "_activities_/a.md", "_records_/2026-11-28/x.md", ".claude/settings.json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual([ln.split()[0] for ln in r.stdout.splitlines()], ["allow", "DENY", "DENY"])
        self.assertEqual(explain("ghost", "x").returncode, 2)
        self.assertFalse(Path("/nonexistent/lastwar-state").exists())

    def test_the_committed_settings_hold_the_model_the_deny_rules_and_the_messaging_setting(self):
        settings = json.loads((REPO / ".claude" / "settings.json").read_text())
        self.assertEqual((settings["model"], settings["effortLevel"]), ("claude-haiku-5-5", "xhigh"))
        self.assertEqual(settings["crossSessionInbound"], "accept")
        deny = settings["permissions"]["deny"]
        for rule in ("Bash(python3 _tools_/cu_bridge.py *)", "Bash(git push * main)", "Bash(git push --force*)"):
            self.assertIn(rule, deny)

    def test_the_committed_settings_wire_every_hook_to_a_script_that_exists(self):
        settings = json.loads((REPO / ".claude" / "settings.json").read_text())
        hooks = settings["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "Stop", "StopFailure", "Notification", "PreToolUse"})
        for groups in hooks.values():
            for group in groups:
                for hook in group["hooks"]:
                    self.assertEqual(hook["type"], "command")
                    script = hook["command"].split("_tools_/claude-hooks/")[1].split()[0].rstrip('"')
                    self.assertTrue((HERE / script).is_file(), script)


if __name__ == "__main__":
    unittest.main()
