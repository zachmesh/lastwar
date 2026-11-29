"""Tests for the Claude Code watchdog (OD-20261126-03): watchdog.py against fake_claude.py, a temporary state folder and a temporary
transcript root. Nothing real is read or started.

Run: python3 -m unittest discover -s _tools_/claude-watchdog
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
WATCHDOG = HERE / "watchdog.py"
FAKE = HERE.parent / "claude-seats" / "fake_claude.py"
SID = "11111111-2222-4333-8444-555555555555"
SID2 = "22222222-2222-4333-8444-555555555555"
TEAM = """coordination:
  execution:
    harness: claude-code
    approved_model: claude-test-haiku
    approved_effort: xhigh-test
    approved_provider: test-provider
seats:
  - key: scribe
    title: '[Last War] Scribe'
  - key: coordinator
    title: '[Last War] Coordinator'
"""


def stamp(minutes_ago):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="claude-watchdog-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.team = self.tmp / "TEAM.yaml"
        self.team.write_text(TEAM)
        self.state = self.tmp / "state"
        self.projects = self.tmp / "projects"
        self.fake = self.tmp / "fake.json"
        self.fake.write_text(json.dumps({"calls": [], "agents": []}))

    def beat(self, seat, status="idle", minutes_ago=5, sid=SID, **extra):
        path = self.state / "heartbeat" / f"{seat}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"seat": seat, "session_id": sid, "status": status, "ts": stamp(minutes_ago), **extra}))

    def session(self, sid=SID, name="[Last War] Scribe", model="claude-test-haiku", effort="xhigh-test", turn=True):
        data = json.loads(self.fake.read_text())
        data["agents"].append({"sessionId": sid, "cwd": "/repo", "name": name, "status": "idle", "kind": "interactive"})
        self.fake.write_text(json.dumps(data))
        if turn:
            folder = self.projects / "-repo"
            folder.mkdir(parents=True, exist_ok=True)
            row = {"type": "assistant", "effort": effort, "timestamp": stamp(1), "message": {"model": model}}
            (folder / f"{sid}.jsonl").write_text(json.dumps(row) + "\n")

    def ledger(self, name, *rows):
        self.state.mkdir(parents=True, exist_ok=True)
        with (self.state / name).open("a") as fh:
            for row in rows:
                fh.write(json.dumps({"ts": stamp(10), **row}) + "\n")

    def run_wd(self, *args, mode="ok"):
        env = dict(os.environ, CLAUDE_BIN=str(FAKE), FAKE_CLAUDE_STATE=str(self.fake), FAKE_CLAUDE_MODE=mode,
                   CLAUDE_PROJECTS_DIR=str(self.projects), LASTWAR_STATE_DIR=str(self.state))
        r = subprocess.run([sys.executable, "-B", str(WATCHDOG), "--team", str(self.team), "--json", *args], capture_output=True,
                           text=True, env=env)
        return r, (json.loads(r.stdout) if r.stdout.strip().startswith("{") else None)

    def row(self, report, seat):
        return next(r for r in report["seats"] if r["seat"] == seat)


class Seats(Case):
    def test_a_healthy_idle_seat_is_ok_and_a_seat_never_started_is_info(self):
        self.beat("scribe", "idle", 120)
        self.session()
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.row(rep, "scribe")["state"], "ok")
        self.assertEqual(self.row(rep, "coordinator")["state"], "info")
        self.assertIn("never started", self.row(rep, "coordinator")["notes"][0])
        self.assertEqual(rep["attention"], [])

    def test_a_failed_waiting_or_silent_seat_needs_attention(self):
        self.beat("scribe", "failed", 3, detail="rate_limit")
        self.session()
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 1)
        self.assertIn("last turn failed (rate_limit)", self.row(rep, "scribe")["notes"][0])
        self.setUp()
        self.beat("scribe", "waiting", 25)
        self.session()
        self.assertIn("waiting 25 min", self.row(self.run_wd()[1], "scribe")["notes"][0])
        self.setUp()
        self.beat("scribe", "started", 60)
        self.session()
        self.assertIn("silent since", self.row(self.run_wd()[1], "scribe")["notes"][0])
        self.assertEqual(self.run_wd("--quiet-minutes", "90")[0].returncode, 0)

    def test_a_session_on_another_model_or_effort_is_drift(self):
        self.beat("scribe")
        self.session(model="claude-opus-5-5", effort="medium")
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 1)
        self.assertIn("drift: model claude-opus-5-5, effort medium", self.row(rep, "scribe")["notes"][0])

    def test_a_session_with_no_turn_is_unreadable_not_ok_and_an_unlisted_one_is_info(self):
        self.beat("scribe")
        self.session(turn=False)
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 1)
        self.assertIn("unreadable", " ".join(self.row(rep, "scribe")["notes"]))
        self.setUp()
        self.beat("scribe")
        folder = self.projects / "-repo"
        folder.mkdir(parents=True)
        (folder / f"{SID}.jsonl").write_text(json.dumps({"type": "assistant", "effort": "xhigh-test", "timestamp": stamp(1),
                                                         "message": {"model": "claude-test-haiku"}}) + "\n")
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.row(rep, "scribe")["state"], "info")
        self.assertIn("not in `claude agents`", self.row(rep, "scribe")["notes"][0])

    def test_the_coordinator_idle_too_long_means_the_clock_may_be_down_unless_it_is_in_shadow(self):
        self.beat("coordinator", "idle", 50, sid=SID2)
        self.session(SID2, "[Last War] Coordinator")
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 1)
        self.assertIn("loop clock may be down", self.row(rep, "coordinator")["notes"][0])
        self.state.mkdir(exist_ok=True)
        (self.state / "shadow.json").write_text(json.dumps({"seats": ["coordinator"]}))
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(self.row(rep, "coordinator")["shadow"])


class Host(Case):
    def test_a_signed_out_claude_or_an_unreadable_listing_needs_attention(self):
        self.beat("scribe")
        self.session()
        r, rep = self.run_wd(mode="logged-out")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not signed in", rep["host"][0]["note"])
        r, rep = self.run_wd(mode="agents-broken")
        self.assertEqual(r.returncode, 1)
        self.assertIn("claude agents unreadable", rep["host"][0]["note"])

    def test_the_ledgers_count_refused_writes_and_guard_errors(self):
        self.beat("scribe")
        self.session()
        self.ledger("scope-ledger.jsonl", {"verdict": "denied", "seat": "scribe"}, {"verdict": "denied", "seat": "scribe"})
        self.ledger("cu-ledger.jsonl", {"verdict": "denied", "seat": "scribe"})
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 0)
        self.assertIn("2 write refused", " ".join(self.row(rep, "scribe")["notes"]))
        self.assertIn("1 computer-use refusal", rep["host"][0]["note"])
        self.ledger("scope-ledger.jsonl", {"verdict": "error", "error": "KeyError"})
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 1)
        self.assertIn("1 hook guard error", " ".join(h["note"] for h in rep["host"]))

    def test_shadow_refusals_are_info_and_old_rows_are_ignored(self):
        self.beat("scribe")
        self.session()
        self.state.mkdir(exist_ok=True)
        (self.state / "shadow.json").write_text(json.dumps({"seats": ["scribe"]}))
        self.ledger("scope-ledger.jsonl", {"verdict": "denied", "seat": "scribe"})
        self.ledger("scope-ledger.jsonl", {"ts": stamp(60 * 48), "verdict": "error"})
        r, rep = self.run_wd()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("refused in shadow mode", " ".join(self.row(rep, "scribe")["notes"]))
        self.assertEqual(rep["shadow"], ["scribe"])


class Report(Case):
    def test_it_writes_its_report_and_one_history_row_and_changes_nothing_else(self):
        self.beat("scribe")
        self.session()
        before = {p.relative_to(self.tmp) for p in self.tmp.rglob("*") if p.is_file()}
        r, _ = self.run_wd()
        self.assertEqual(r.returncode, 0)
        after = {p.relative_to(self.tmp) for p in self.tmp.rglob("*") if p.is_file()}
        self.assertEqual(after - before, {Path("state/watchdog/report.json"), Path("state/watchdog/history.jsonl")})
        row = json.loads((self.state / "watchdog" / "history.jsonl").read_text().splitlines()[0])
        self.assertEqual((row["seats"], row["ok"], row["attention"]), (2, 1, []))
        r, _ = self.run_wd("--no-write")
        self.assertEqual(len((self.state / "watchdog" / "history.jsonl").read_text().splitlines()), 1)

    def test_text_output_and_an_unreadable_roster(self):
        self.beat("scribe", "failed", 3)
        self.session()
        env = dict(os.environ, CLAUDE_BIN=str(FAKE), FAKE_CLAUDE_STATE=str(self.fake), CLAUDE_PROJECTS_DIR=str(self.projects),
                   LASTWAR_STATE_DIR=str(self.state))
        r = subprocess.run([sys.executable, "-B", str(WATCHDOG), "--team", str(self.team), "--no-write"], capture_output=True,
                           text=True, env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("watchdog", r.stdout.splitlines()[0])
        self.assertIn("attention: scribe", r.stdout.splitlines()[0])
        self.assertNotIn("prompt", r.stdout)
        r = subprocess.run([sys.executable, "-B", str(WATCHDOG), "--team", str(self.tmp / "none.yaml")], capture_output=True, text=True,
                           env=env)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
