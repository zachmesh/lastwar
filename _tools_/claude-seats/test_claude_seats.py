"""Tests for the Claude Code harness (OD-20261126-03): claude_seats.py itself, spawn_seat.py and model_guard.py under
`coordination.execution.harness: claude-code`, all against fake_claude.py and a temporary transcript root. Nothing real starts.

Run: python3 -m unittest discover -s _tools_/claude-seats
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
SEATS = HERE / "claude_seats.py"
SPAWN = TOOLS / "spawn-seat" / "spawn_seat.py"
GUARD = TOOLS / "model-guard" / "model_guard.py"
FAKE = HERE / "fake_claude.py"
SID = "11111111-2222-4333-8444-555555555555"
TEAM = f"""coordination:
  execution:
    harness: claude-code
    approved_model: claude-test-haiku
    approved_effort: xhigh-test
    approved_provider: test-provider
seats:
  - key: scribe
    session_id: session-{SID}
    assignment: assigned
"""
SETTINGS = {"model": "claude-test-haiku", "effortLevel": "xhigh-test"}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="claude-seats-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        (self.repo / ".claude").mkdir(parents=True)
        self.team = self.repo / "TEAM.yaml"
        self.team.write_text(TEAM)
        self.settings(SETTINGS)
        self.projects = self.tmp / "projects"
        self.state = self.tmp / "fake.json"
        self.prompt = self.tmp / "bootstrap.md"
        self.prompt.write_text("You are the scribe seat.\n")

    def settings(self, data):
        (self.repo / ".claude" / "settings.json").write_text(json.dumps(data))

    def env(self, mode="ok"):
        return dict(os.environ, CLAUDE_BIN=str(FAKE), CLAUDE_PROJECTS_DIR=str(self.projects), FAKE_CLAUDE_STATE=str(self.state),
                    FAKE_CLAUDE_MODE=mode)

    def run_py(self, tool, *args, mode="ok"):
        return subprocess.run([sys.executable, "-B", str(tool), *args], capture_output=True, text=True, env=self.env(mode))

    def spawn(self, *args, mode="ok"):
        return self.run_py(SPAWN, "--team", str(self.team), "--title", "[Last War] Scribe", "--prompt-file", str(self.prompt),
                           "--settle-seconds", "0", "--settle-attempts", "2", *args, mode=mode)

    def state_agent_id(self):
        return json.loads(self.state.read_text())["agents"][-1]["sessionId"]

    def calls(self):
        return json.loads(self.state.read_text())["calls"] if self.state.exists() else []

    def seed(self, model="claude-test-haiku", effort="xhigh-test", listed=True):
        """A seat that already ran one turn, as the guard finds it."""
        folder = self.projects / "-some-folder"
        folder.mkdir(parents=True, exist_ok=True)
        row = {"type": "assistant", "effort": effort, "timestamp": "2026-11-26T21:00:00Z", "message": {"model": model}}
        (folder / f"{SID}.jsonl").write_text(json.dumps(row) + "\n")
        agents = [{"sessionId": SID, "cwd": "/some/folder", "name": "[Last War] Scribe", "status": "idle", "kind": "interactive"}]
        self.state.write_text(json.dumps({"calls": [], "agents": agents if listed else []}))


class Spawn(Case):
    def test_a_seat_starts_in_the_background_with_the_policy_fixed_and_is_read_back(self):
        r = self.spawn()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertRegex(lines[0], r"^session session-[0-9a-f-]{36}$")
        self.assertEqual(lines[1], "model claude-test-haiku xhigh-test (read back)")
        call = self.calls()[0]
        argv = call["argv"]
        for flag, value in (("--model", "claude-test-haiku"), ("--effort", "xhigh-test"), ("--name", "[Last War] Scribe"),
                            ("--permission-mode", "auto")):
            self.assertEqual(argv[argv.index(flag) + 1], value, flag)
        self.assertIn("--bg", argv)
        self.assertNotIn("--session-id", argv)                                   # --bg ignores it; the id is read back
        self.assertEqual(lines[0].split("session-", 1)[1], self.state_agent_id())
        self.assertEqual(Path(call["cwd"]).resolve(), self.repo.resolve())        # the folder holding TEAM.yaml
        self.assertEqual(call["prompt_chars"], len(self.prompt.read_text()))
        self.assertNotIn("scribe seat", r.stdout + r.stderr)                       # the prompt text is never echoed

    def test_settings_that_disagree_with_the_policy_start_nothing(self):
        self.settings({"model": "claude-opus-5-5", "effortLevel": "xhigh-test"})
        r = self.spawn()
        self.assertEqual(r.returncode, 2)
        self.assertIn("settings model claude-opus-5-5", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_session_that_came_up_on_another_model_fails_loudly_with_the_stop_command(self):
        r = self.spawn(mode="drift")
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAILED: model differs: model claude-opus-5-5; effort medium", r.stderr)
        self.assertIn("claude stop ", r.stderr)

    def test_no_turn_or_a_failed_start_is_a_failure_never_a_pass(self):
        r = self.spawn(mode="no-turn")
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not be read back (no assistant turn yet)", r.stderr)
        self.setUp()
        r = self.spawn(mode="start-fails")
        self.assertEqual(r.returncode, 1)
        self.assertIn("did not start", r.stderr)
        self.assertNotIn("session session-", r.stdout)

    def test_dry_run_and_the_overrides_that_do_not_exist(self):
        r = self.spawn("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("as a Claude Code session", r.stdout)
        self.assertIn("claude-test-haiku xhigh-test", r.stdout)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.spawn("--model", "claude-opus-5-5").returncode, 2)


class Inspect(Case):
    def test_inspect_reads_the_last_turn_and_the_listing(self):
        self.seed()
        r = self.run_py(SEATS, "inspect", "--session", f"session-{SID}", "--runtime", "dsh", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        view = json.loads(r.stdout)
        self.assertEqual(view["model"], {"model": "claude-test-haiku", "reasoningEffort": "xhigh-test"})
        self.assertTrue(view["listed"])
        self.assertEqual(view["turns"], 1)
        self.assertIsNotNone(view["last_event_ms"])

    def test_a_seat_with_no_transcript_is_unreadable(self):
        r = self.run_py(SEATS, "inspect", "--session", SID, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["model"], {})

    def test_a_bad_id_is_a_usage_error(self):
        self.assertEqual(self.run_py(SEATS, "inspect", "--session", "nope").returncode, 2)

    def test_settings_check(self):
        self.assertEqual(self.run_py(SEATS, "settings-check", "--team", str(self.team)).returncode, 0)
        self.settings({"model": "claude-test-haiku"})
        r = self.run_py(SEATS, "settings-check", "--team", str(self.team))
        self.assertEqual(r.returncode, 1)
        self.assertIn("effortLevel None", r.stderr)


class Guard(Case):
    def test_quiet_when_every_seat_and_the_settings_hold(self):
        self.seed()
        r = self.run_py(GUARD, "--team", str(self.team))
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_a_drifted_seat_or_settings_file_is_unfixed_drift(self):
        self.seed(model="claude-sonnet-5-5", effort="high")
        r = self.run_py(GUARD, "--team", str(self.team), "--apply")
        self.assertEqual(r.returncode, 1)
        self.assertIn("DRIFT (claude-code: /model in the seat, or respawn)", r.stdout)
        self.seed()
        self.settings({"model": "claude-sonnet-5-5", "effortLevel": "xhigh-test"})
        r = self.run_py(GUARD, "--team", str(self.team))
        self.assertEqual(r.returncode, 1)
        self.assertIn("settings model claude-sonnet-5-5", r.stdout)

    def test_a_seat_with_no_turn_is_unreadable_not_healthy(self):
        self.state.write_text(json.dumps({"calls": [], "agents": []}))
        r = self.run_py(GUARD, "--team", str(self.team))
        self.assertEqual(r.returncode, 1)
        self.assertIn("UNREADABLE", r.stdout)


class LiveRepository(unittest.TestCase):
    def test_the_committed_settings_match_the_live_policy(self):
        """Every Claude Code session opened in this folder starts on the approved model and effort."""
        repo = TOOLS.parent
        sys.path.insert(0, str(HERE))
        import claude_seats
        self.assertEqual(claude_seats.settings_check(repo / "TEAM.yaml", repo), [])
        self.assertEqual(claude_seats.load_policy(repo / "TEAM.yaml")["model"], "claude-haiku-5-5")
        self.assertEqual(claude_seats.load_policy(repo / "TEAM.yaml")["effort"], "xhigh")


if __name__ == "__main__":
    unittest.main()
