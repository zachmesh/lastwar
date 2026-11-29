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
REPO_TOOLS = TOOLS
TICK = TOOLS / "claude-seats" / "tick.py"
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
    title: '[Last War] Scribe'
    principal: zhenc
    session_id: session-{SID}
    assignment: assigned
    responsibilities:
      - fold verified records into activities and knowledge
    write_scopes:
      - _activities_/
    excluded_write_scopes:
      - _records_/
"""
SETTINGS = {"model": "claude-test-haiku", "effortLevel": "xhigh-test"}
AGENT = "---\nname: lastwar-scribe\nmodel: claude-test-haiku\neffort: xhigh-test\n---\n\nYou are the scribe seat.\n"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="claude-seats-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        (self.repo / ".claude").mkdir(parents=True)
        self.team = self.repo / "TEAM.yaml"
        self.team.write_text(TEAM)
        self.settings(SETTINGS)
        self.agent(AGENT)
        self.projects = self.tmp / "projects"
        self.state = self.tmp / "fake.json"
        self.prompt = self.tmp / "bootstrap.md"
        self.prompt.write_text("You are the scribe seat.\n")

    def settings(self, data):
        (self.repo / ".claude" / "settings.json").write_text(json.dumps(data))

    def agent(self, text):
        (self.repo / ".claude" / "agents").mkdir(parents=True, exist_ok=True)
        (self.repo / ".claude" / "agents" / "lastwar-scribe.md").write_text(text)

    def env(self, mode="ok"):
        return dict(os.environ, CLAUDE_BIN=str(FAKE), CLAUDE_PROJECTS_DIR=str(self.projects), FAKE_CLAUDE_STATE=str(self.state),
                    FAKE_CLAUDE_MODE=mode, LASTWAR_STATE_DIR=str(self.tmp / "lastwar-state"))

    def run_py(self, tool, *args, mode="ok"):
        return subprocess.run([sys.executable, "-B", str(tool), *args], capture_output=True, text=True, env=self.env(mode))

    def spawn(self, *args, mode="ok"):
        return self.run_py(SPAWN, "--team", str(self.team), "--title", "[Last War] Scribe", "--prompt-file", str(self.prompt),
                           "--settle-seconds", "0", "--settle-attempts", "2", "--desktop-wait", "1", *args, mode=mode)

    def calls(self):
        return json.loads(self.state.read_text())["calls"] if self.state.exists() else []

    def starts(self):
        return [c for c in self.calls() if "argv" in c]

    def handoffs(self):
        return [c["desktop"] for c in self.calls() if "desktop" in c]

    def seed(self, model="claude-test-haiku", effort="xhigh-test", listed=True):
        """A seat that already ran one turn, as the guard finds it."""
        folder = self.projects / "-some-folder"
        folder.mkdir(parents=True, exist_ok=True)
        row = {"type": "assistant", "effort": effort, "timestamp": "2026-11-26T21:00:00Z", "message": {"model": model}}
        (folder / f"{SID}.jsonl").write_text(json.dumps(row) + "\n")
        agents = [{"sessionId": SID, "cwd": "/some/folder", "name": "[Last War] Scribe", "status": "idle", "kind": "interactive"}]
        self.state.write_text(json.dumps({"calls": [], "agents": agents if listed else []}))


class Spawn(Case):
    def test_a_seat_starts_as_its_agent_with_the_policy_fixed_is_read_back_and_opened_in_the_desktop_app(self):
        r = self.spawn()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertRegex(lines[0], r"^session session-[0-9a-f-]{36}$")
        self.assertEqual(lines[1], "model claude-test-haiku xhigh-test (read back)")
        self.assertEqual(lines[2], "desktop opened")
        sid = lines[0].split("session-", 1)[1]
        call = self.starts()[0]
        argv = call["argv"]
        for flag, value in (("--model", "claude-test-haiku"), ("--effort", "xhigh-test"), ("--name", "[Last War] Scribe"),
                            ("--permission-mode", "bypassPermissions"), ("--agent", "lastwar-scribe"), ("--session-id", sid)):
            self.assertEqual(argv[argv.index(flag) + 1], value, flag)
        self.assertIn("-p", argv)
        self.assertNotIn("--bg", argv)                                          # a --bg session is not shown in the Desktop sidebar
        self.assertEqual(Path(call["cwd"]).resolve(), self.repo.resolve())        # the folder holding TEAM.yaml
        self.assertEqual(call["prompt_chars"], len(self.prompt.read_text()))
        self.assertNotIn("scribe seat", r.stdout + r.stderr)                       # the prompt text is never echoed
        self.assertEqual(self.handoffs(), [sid])
        self.assertEqual(Path(self.calls()[-1]["cwd"]).resolve(), self.repo.resolve())
        self.assertIs(self.calls()[-1]["tty"], True)                            # claude --desktop needs a terminal, not redirected output

    def test_the_seat_comes_from_the_title_or_from_an_argument_and_the_default_prompt_is_its_bootstrap(self):
        (self.repo / "_seats_" / "scribe").mkdir(parents=True)
        (self.repo / "_seats_" / "scribe" / "bootstrap.md").write_text("Bootstrap of the scribe.\n")
        r = self.run_py(SPAWN, "--team", str(self.team), "--title", "[Last War] Scribe", "--settle-seconds", "0", "--no-desktop")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.starts()[0]["prompt_chars"], len("Bootstrap of the scribe.\n"))
        self.assertIn("desktop skipped", r.stdout)
        self.assertEqual(self.handoffs(), [])
        r = self.run_py(SPAWN, "--team", str(self.team), "--title", "[Last War] Nobody", "--dry-run")
        self.assertEqual(r.returncode, 2)
        self.assertIn("pass --seat KEY", r.stderr)
        r = self.run_py(SPAWN, "--team", str(self.team), "--title", "[Last War] Nobody", "--seat", "scribe", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.run_py(SPAWN, "--team", str(self.team), "--title", "x", "--seat", "ghost", "--dry-run").returncode, 2)

    def test_settings_or_an_agent_file_that_disagree_with_the_policy_start_nothing(self):
        self.settings({"model": "claude-opus-5-5", "effortLevel": "xhigh-test"})
        r = self.spawn()
        self.assertEqual(r.returncode, 2)
        self.assertIn("settings model claude-opus-5-5", r.stderr)
        self.assertEqual(self.calls(), [])
        self.settings(SETTINGS)
        self.agent(AGENT.replace("claude-test-haiku", "claude-opus-5-5"))
        r = self.spawn()
        self.assertEqual(r.returncode, 2)
        self.assertIn("agent file model claude-opus-5-5", r.stderr)
        (self.repo / ".claude" / "agents" / "lastwar-scribe.md").unlink()
        self.assertIn("lastwar-scribe.md unreadable", self.spawn().stderr)
        self.assertEqual(self.calls(), [])

    def test_a_session_that_came_up_on_another_model_fails_loudly_and_is_not_handed_to_the_desktop_app(self):
        r = self.spawn(mode="drift")
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAILED: model differs: model claude-opus-5-5; effort medium", r.stderr)
        self.assertIn("not handed to the Desktop app", r.stderr)
        self.assertEqual(self.handoffs(), [])

    def test_no_turn_a_failed_start_or_an_ignored_session_id_is_a_failure_never_a_pass(self):
        r = self.spawn(mode="no-turn")
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not be read back (no assistant turn yet)", r.stderr)
        self.setUp()
        r = self.spawn(mode="start-fails")
        self.assertEqual(r.returncode, 1)
        self.assertIn("did not start", r.stderr)
        self.assertIn("may hold a partial first turn", r.stderr)
        self.setUp()
        r = self.spawn(mode="no-session-id")                                     # a CLI that makes its own id: nothing to read back
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not be read back", r.stderr)
        self.assertEqual(self.handoffs(), [])

    def test_a_failed_start_says_what_claude_said_and_a_signed_out_claude_starts_nothing(self):
        r = self.spawn(mode="start-fails")
        self.assertIn("claude exited 3: Failed to authenticate", r.stderr)
        self.assertNotIn("scribe seat", r.stderr)                                  # the prompt text is never echoed
        self.setUp()
        r = self.spawn(mode="logged-out")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not signed in on this host (run `claude auth login --claudeai`", r.stderr)
        self.assertEqual(self.starts(), [])                                         # no first turn was attempted
        self.assertEqual(self.handoffs(), [])
        self.setUp()
        r = self.spawn("--no-desktop", mode="auth-unknown")                         # a CLI that cannot say must not block a start
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_bootstrap_that_starts_with_frontmatter_is_passed_as_the_prompt_not_as_an_option(self):
        self.prompt.write_text("---\ntitle: Bootstrap\n---\nYou are the scribe seat.\n")
        r = self.spawn("--no-desktop")
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.starts()[0]["argv"]
        self.assertEqual(argv[-1], "--")                                           # the prompt itself is the argument after it
        self.assertEqual(self.starts()[0]["prompt_chars"], len(self.prompt.read_text()))

    def test_shadow_mode_is_set_before_the_first_turn_and_the_prompt_says_read_only(self):
        r = self.spawn("--no-desktop", "--shadow")
        self.assertEqual(r.returncode, 0, r.stderr)
        shadow = json.loads((self.tmp / "lastwar-state" / "shadow.json").read_text())
        self.assertEqual(shadow, {"seats": ["scribe"]})
        self.assertGreater(self.starts()[0]["prompt_chars"], len(self.prompt.read_text()) + 200)     # the preamble came first
        self.setUp()
        r = self.spawn("--no-desktop", "--shadow", "--dry-run")                       # a dry run changes nothing
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.tmp / "lastwar-state" / "shadow.json").exists())

    def test_a_seat_never_gets_an_api_key_unless_asked(self):
        os.environ["ANTHROPIC_API_KEY"] = "sk-test-not-real"
        self.addCleanup(os.environ.pop, "ANTHROPIC_API_KEY", None)
        r = self.spawn("--no-desktop")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIs(self.starts()[0]["api_key_in_env"], False)
        self.setUp()
        os.environ["CLAUDE_SEATS_KEEP_API_KEY"] = "1"
        self.addCleanup(os.environ.pop, "CLAUDE_SEATS_KEEP_API_KEY", None)
        self.assertEqual(self.spawn("--no-desktop").returncode, 0)
        self.assertIs(self.starts()[0]["api_key_in_env"], True)

    def test_a_desktop_handoff_that_fails_is_exit_3_with_the_command_to_run(self):
        r = self.spawn(mode="desktop-fails")
        self.assertEqual(r.returncode, 3)
        self.assertIn("desktop not opened (exited 1: desktop refused)", r.stdout)
        self.assertIn("model claude-test-haiku xhigh-test (read back)", r.stdout)
        sid = r.stdout.splitlines()[0].split("session-", 1)[1]
        self.assertIn(f"claude --desktop --resume {sid}", r.stderr)

    def test_a_handoff_that_stays_up_counts_as_started(self):
        r = self.spawn(mode="desktop-hangs")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("desktop started, still running", r.stdout)

    def test_dry_run_and_the_overrides_that_do_not_exist(self):
        r = self.spawn("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("as a Claude Code session (agent lastwar-scribe)", r.stdout)
        self.assertIn("claude-test-haiku xhigh-test", r.stdout)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.spawn("--model", "claude-opus-5-5").returncode, 2)


class Shadow(Case):
    def shadow(self, *args):
        return self.run_py(SEATS, "shadow", "--team", str(self.team), *args)

    def test_seats_go_into_and_out_of_shadow_mode(self):
        self.assertEqual(self.shadow("list").stdout.strip(), "shadow: none")
        self.assertEqual(self.shadow("on", "scribe").stdout.strip(), "shadow: scribe")
        self.assertEqual(self.shadow("list").stdout.strip(), "shadow: scribe")
        self.assertEqual(self.shadow("off", "scribe").stdout.strip(), "shadow: none")
        self.shadow("on", "scribe")
        self.assertEqual(self.shadow("off").stdout.strip(), "shadow: none")             # no key lifts every seat

    def test_an_unknown_seat_or_no_seat_is_a_usage_error(self):
        r = self.shadow("on", "ghost")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not a seat", r.stderr)
        self.assertEqual(self.shadow("on").returncode, 2)


class Send(Case):
    """`send` resumes a seat headless only when no Desktop process holds it."""

    def send(self, *args, mode="ok", message="Please read the queue and reply."):
        return self.run_py(SEATS, "send", "--team", str(self.team), "--seat", "scribe", "--message", message, *args, mode=mode)

    def seed_unlisted(self, status=None):
        """The seat's session, with a transcript that names the folder it was started in, and no live process (or one in `status`)."""
        self.seed(listed=status is not None)
        if status:
            rows = json.loads(self.state.read_text())
            rows["agents"][0]["status"] = status
            self.state.write_text(json.dumps(rows))
        (self.projects / "-some-folder" / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "cwd": str(self.repo)}) + "\n")

    def test_a_seat_with_no_process_gets_the_assignment_headless_and_its_reply_comes_back(self):
        self.seed_unlisted()
        r = self.send()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "STATUS: done\nARTIFACT: none\nMEASUREMENT: 1\nNEXT: wait")
        call = [c for c in self.calls() if "resume" in c][0]
        argv = call["argv"]
        self.assertEqual(call["resume"], SID)
        for flag, value in (("--resume", SID), ("--agent", "lastwar-scribe"), ("--model", "claude-test-haiku"),
                            ("--effort", "xhigh-test"), ("--permission-mode", "bypassPermissions"), ("--output-format", "json")):
            self.assertEqual(argv[argv.index(flag) + 1], value, flag)
        self.assertIn("-p", argv)
        self.assertEqual(call["prompt_chars"], len("Please read the queue and reply."))
        self.assertEqual(Path(call["cwd"]).resolve(), self.repo.resolve())          # the folder the transcript names
        self.assertFalse(call["api_key_in_env"])
        self.assertEqual(self.handoffs(), [])

    def test_the_result_is_found_in_a_list_and_json_output_names_the_session(self):
        self.seed_unlisted()
        r = self.send("--json", mode="resume-array")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual((out["sent"], out["session"]), (True, f"session-{SID}"))
        self.assertTrue(out["reply"].startswith("STATUS: done"))

    def test_a_seat_a_desktop_process_holds_is_never_resumed(self):
        for status, word in (("idle", "SendMessage"), ("busy", "try again later")):
            self.seed_unlisted(status)
            r = self.send()
            self.assertEqual(r.returncode, 3, r.stderr)
            self.assertIn(word, r.stderr)
            self.assertEqual(r.stdout.strip(), "")
            self.assertEqual([c for c in self.calls() if "resume" in c], [])
        self.assertEqual(json.loads(self.send("--json").stdout)["reason"], "busy")

    def test_a_failed_delivery_is_exit_1_and_never_echoes_the_message(self):
        self.seed_unlisted()
        for mode in ("resume-fails", "resume-error", "resume-other-session"):
            r = self.send(mode=mode, message="SECRET assignment text")
            self.assertEqual(r.returncode, 1, mode)
            self.assertNotIn("SECRET", r.stdout + r.stderr, mode)
        self.assertIn("exited 1", self.send(mode="resume-fails").stderr)
        self.assertIn("another session", self.send(mode="resume-other-session").stderr)

    def test_a_signed_out_claude_an_unknown_seat_or_a_bad_session_is_a_usage_error(self):
        self.seed_unlisted()
        r = self.send(mode="logged-out")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not signed in", r.stderr)
        r = self.run_py(SEATS, "send", "--team", str(self.team), "--seat", "ghost", "--message", "x")
        self.assertEqual((r.returncode, "not a seat" in r.stderr), (2, True))
        self.assertEqual(self.send("--session", "nonsense").returncode, 2)
        self.assertEqual([c for c in self.calls() if "resume" in c], [])


class PermissionMode(Case):
    """Owner order 2026-11-29 19:50Z: every seat starts in bypassPermissions; the operator, a shadow seat and a seatless start in auto."""

    def mode_of(self, argv):
        return argv[argv.index("--permission-mode") + 1]

    def test_the_rule_for_each_seat(self):
        sys.path.insert(0, str(REPO_TOOLS / "claude-seats"))
        old = os.environ.get("LASTWAR_STATE_DIR")
        os.environ["LASTWAR_STATE_DIR"] = str(self.tmp / "mode-state")
        try:
            import claude_seats as seats
            for seat in ("coordinator", "integrator", "scribe", "planner", "strategist", "researcher", "scout", "coach", "toolsmith"):
                self.assertEqual(seats.seat_permission_mode(seat), "bypassPermissions", seat)
            self.assertEqual(seats.seat_permission_mode("operator"), "auto")
            self.assertEqual(seats.seat_permission_mode(None), "auto")
            self.assertEqual(seats.seat_permission_mode("planner", shadow=True), "auto")
        finally:
            sys.path.pop(0)
            if old is None:
                os.environ.pop("LASTWAR_STATE_DIR", None)
            else:
                os.environ["LASTWAR_STATE_DIR"] = old

    def test_a_shadow_start_stays_in_auto(self):
        r = self.spawn("--no-desktop", "--shadow")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.mode_of(self.starts()[0]["argv"]), "auto")

    def test_a_send_to_a_shadow_seat_stays_in_auto(self):
        self.seed(listed=False)
        (self.projects / "-some-folder" / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "cwd": str(self.repo)}) + "\n")
        (self.tmp / "lastwar-state").mkdir(exist_ok=True)
        (self.tmp / "lastwar-state" / "shadow.json").write_text(json.dumps({"seats": ["scribe"]}))
        r = self.run_py(SEATS, "send", "--team", str(self.team), "--seat", "scribe", "--message", "ping")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.mode_of([c for c in self.calls() if "resume" in c][0]["argv"]), "auto")


class Tick(Case):
    """tick.py: the coordinator's clock outside a session hands one tick to the seat and records the outcome, never the text."""

    def tick(self, *args, mode="ok"):
        return self.run_py(TICK, "--team", str(self.team), "--seat", "scribe", "--session", SID, "--message", "SECRET tick text",
                           "--retry-wait", "0", *args, mode=mode)

    def rows(self):
        path = self.tmp / "lastwar-state" / "ticks.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def seed_unlisted(self, listed=False):
        self.seed(listed=listed)
        (self.projects / "-some-folder" / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "cwd": str(self.repo)}) + "\n")

    def test_a_tick_reaches_the_seat_and_only_the_outcome_is_recorded(self):
        self.seed_unlisted()
        r = self.tick("--auth-check")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.rows()[-1]
        self.assertEqual((row["outcome"], row["code"], row["seat"]), ("sent", 0, "scribe"))
        self.assertGreater(row["reply_chars"], 0)
        self.assertIn("logged_in", row)
        text = (self.tmp / "lastwar-state" / "ticks.jsonl").read_text()
        self.assertNotIn("SECRET", text)
        self.assertNotIn("STATUS", text)

    def test_a_seat_a_desktop_process_holds_is_retried_then_skipped(self):
        self.seed_unlisted(listed=True)
        r = self.tick("--retries", "1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.rows()[-1]["outcome"], "skipped")
        self.assertEqual([c for c in self.calls() if "resume" in c], [])

    def test_a_failed_delivery_is_recorded_and_exits_1(self):
        self.seed_unlisted()
        r = self.tick(mode="resume-fails")
        self.assertEqual(r.returncode, 1)
        self.assertEqual((self.rows()[-1]["outcome"], self.rows()[-1]["code"]), ("failed", 1))
        self.assertNotIn("SECRET", r.stdout + r.stderr + (self.tmp / "lastwar-state" / "ticks.jsonl").read_text())


class SeatAgents(Case):
    def test_the_generated_agent_files_match_the_roster(self):
        agents = REPO_TOOLS / "claude-seats" / "seat_agents.py"
        r = self.run_py(agents, "check", "--team", str(self.team))
        self.assertEqual(r.returncode, 1)                                          # the fixture holds a hand-written agent file
        self.assertIn("lastwar-scribe.md differs", r.stderr)
        self.assertEqual(self.run_py(agents, "write", "--team", str(self.team)).returncode, 0)
        r = self.run_py(agents, "check", "--team", str(self.team))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        text = (self.repo / ".claude" / "agents" / "lastwar-scribe.md").read_text()
        self.assertIn("model: claude-test-haiku\neffort: xhigh-test\n", text)
        self.assertIn("disallowedTools: CronCreate, CronDelete, ScheduleWakeup, mcp__computer-use", text)
        self.assertIn("`_activities_/`", text)
        (self.repo / ".claude" / "agents" / "lastwar-ghost.md").write_text(AGENT)
        r = self.run_py(agents, "check", "--team", str(self.team))
        self.assertEqual(r.returncode, 1)
        self.assertIn("lastwar-ghost.md is no seat's agent file", r.stderr)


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

    def test_an_agent_file_off_the_policy_is_drift(self):
        self.seed()
        self.agent(AGENT.replace("xhigh-test", "low"))
        r = self.run_py(GUARD, "--team", str(self.team))
        self.assertEqual(r.returncode, 1)
        self.assertIn("agent file effort low", r.stdout)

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
        import seat_agents
        self.assertEqual(seat_agents.check(repo / "TEAM.yaml"), [])                # every seat's agent file is what the roster renders
        self.assertEqual(claude_seats.load_policy(repo / "TEAM.yaml")["model"], "claude-haiku-5-5")
        self.assertEqual(claude_seats.load_policy(repo / "TEAM.yaml")["effort"], "xhigh")


if __name__ == "__main__":
    unittest.main()
