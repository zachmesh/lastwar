#!/usr/bin/env python3
"""The Claude Code watchdog (OD-20261126-03, phase 3 of the plan): one deterministic check of the seats, report-only.

  python3 _tools_/claude-watchdog/watchdog.py [--team TEAM.yaml] [--quiet-minutes 45] [--json] [--no-write]

It reads what the hooks and Claude Code already record and answers, per roster seat, ok, info or attention:

  heartbeat   ~/.claude/lastwar/heartbeat/<seat>.json (written by the hooks): never started (info), last turn failed or waiting on a
              prompt (attention), a seat that is running but silent for --quiet-minutes (attention); an idle seat is fine
  session     the heartbeat's session in `claude agents --json`, and the model and effort on its transcript against TEAM.yaml
  shadow      seats in shadow mode (`claude_seats.py shadow list`) and the writes or schedules the guards refused them (info)
  host        `claude auth status` (a signed-out claude starts nothing), and the hook ledgers: refused writes, computer-use refusals,
              guard errors in the last --window-hours

It restarts nothing, messages nobody and changes no file except its own report, `<state>/watchdog/report.json`, and one summary row
in `<state>/watchdog/history.jsonl` (`--no-write` skips both). A Desktop scheduled task runs it every 30 minutes and acts on a
non-zero exit; the model there reads the report and acts only on attention. Output holds seat keys, session id prefixes, model names,
counts and short reason texts: no prompt text, token or URL. Exit 0 nothing needs attention, 1 something does, 2 usage.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent


def load_seats_module():
    if "claude_seats_for_watchdog" in sys.modules:                 # one module object, so its Usage is the one main() catches
        return sys.modules["claude_seats_for_watchdog"]
    path = HERE.parent / "claude-seats" / "claude_seats.py"
    spec = importlib.util.spec_from_file_location("claude_seats_for_watchdog", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["claude_seats_for_watchdog"] = module
    spec.loader.exec_module(module)
    return module


def parse(stamp):
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None


def ledger(path: Path, since: datetime) -> list[dict]:
    rows = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return rows
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        when = parse(row.get("ts")) if isinstance(row, dict) else None
        if when and when >= since:
            rows.append(row)
    return rows


def check_seat(seats, key: str, policy: dict, beat: dict, listing, now: datetime, quiet: int, shadow: bool) -> dict:
    """One seat's row. The coordinator holds the only clock once the harness is claude-code: idle for 30 minutes means no tick."""
    notes, level = [], "ok"

    def flag(new: str, text: str):
        nonlocal level
        notes.append(text)
        if new == "attention" or level == "ok":
            level = new

    sid = str(beat.get("session_id") or "")
    if not beat:
        return {"seat": key, "state": "info", "notes": ["never started (no heartbeat)"], "session": None, "shadow": shadow}
    status, when = beat.get("status"), parse(beat.get("ts"))
    age = int((now - when).total_seconds() // 60) if when else None
    if status == "failed":
        flag("attention", f"its last turn failed ({beat.get('detail') or 'no detail'}) {age} min ago")
    elif status == "waiting" and age is not None and age >= 10:
        flag("attention", f"waiting {age} min on a notification (a permission prompt?)")
    elif status == "started" and age is not None and age >= quiet:
        flag("attention", f"started {age} min ago and silent since")
    elif key == "coordinator" and policy.get("harness") == "claude-code" and not shadow and age is not None and age >= 30:
        flag("attention", f"no turn for {age} min: the coordinator's loop clock may be down")
    if sid and listing is not None:
        row = next((r for r in listing if r.get("sessionId") == sid), None)
        if row is None:
            flag("info", "session not in `claude agents` (finished, or not a background session)")
        view = seats.inspect(sid, listing)
        problems = seats.drift(view, policy)
        if problems == ["unreadable"]:
            flag("attention", "model and effort unreadable (no assistant turn on the transcript)")
        elif problems:
            flag("attention", "drift: " + ", ".join(problems))
    return {"seat": key, "state": level, "notes": notes, "session": sid[:8] or None, "status": status, "age_minutes": age,
            "shadow": shadow}


def run(team: Path, quiet: int, window_hours: int, write: bool) -> dict:
    seats = load_seats_module()
    policy = seats.load_policy(team)
    keys = seats.roster_keys(team)
    state = seats.state_dir()
    now = datetime.now(timezone.utc)
    shadow = set(seats.shadow_seats())
    host = []
    problem = seats.auth_problem()
    if problem:
        host.append({"state": "attention", "note": problem})
    try:
        listing = seats.agents()
    except seats.Usage as exc:
        listing = None
        host.append({"state": "attention", "note": f"claude agents unreadable: {exc}"})
    rows = []
    for key in keys:
        try:
            beat = json.loads((state / "heartbeat" / f"{key}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            beat = {}
        rows.append(check_seat(seats, key, policy, beat, listing, now, quiet, key in shadow))
    since = now - timedelta(hours=window_hours)
    scope = ledger(state / "scope-ledger.jsonl", since)
    cu = ledger(state / "cu-ledger.jsonl", since)
    by_seat = {}
    for row in scope:
        if row.get("verdict") in ("denied", "warned"):
            by_seat.setdefault(row.get("seat"), 0)
            by_seat[row.get("seat")] += 1
    for row in rows:
        refused = by_seat.get(row["seat"], 0)
        if refused and row["shadow"]:
            row["notes"].append(f"{refused} write or schedule refused in shadow mode in {window_hours} h")
            row["state"] = "info" if row["state"] == "ok" else row["state"]
        elif refused:
            row["notes"].append(f"{refused} write refused by the scope guard in {window_hours} h")
            row["state"] = "info" if row["state"] == "ok" else row["state"]
    errors = [r for r in scope + cu if r.get("verdict") == "error"]
    if errors:
        host.append({"state": "attention", "note": f"{len(errors)} hook guard error(s) in {window_hours} h (a guard failed open or closed)"})
    cu_refused = sum(1 for r in cu if r.get("verdict") in ("denied", "refused"))
    if cu_refused:
        host.append({"state": "info", "note": f"{cu_refused} computer-use refusal(s) in {window_hours} h"})
    attention = [r["seat"] for r in rows if r["state"] == "attention"] + ["host" for h in host if h["state"] == "attention"]
    report = {"ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "seats": rows, "host": host, "attention": attention,
              "shadow": sorted(shadow), "harness": policy["harness"]}
    if write:
        out = state / "watchdog"
        out.mkdir(parents=True, exist_ok=True)
        tmp = out / "report.json.tmp"
        tmp.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        tmp.replace(out / "report.json")
        with (out / "history.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": report["ts"], "attention": attention, "seats": len(rows),
                                 "ok": sum(1 for r in rows if r["state"] == "ok")}, sort_keys=True) + "\n")
    return report


def render(report: dict) -> str:
    lines = [f"watchdog {report['ts']}: " + ("attention: " + ", ".join(report["attention"]) if report["attention"] else "nothing needs attention")]
    for h in report["host"]:
        lines.append(f"  {h['state']:<9} host         {h['note']}")
    for r in report["seats"]:
        mark = " (shadow)" if r.get("shadow") else ""
        lines.append(f"  {r['state']:<9} {r['seat']:<12} {r.get('session') or '-':<8}{mark} " + "; ".join(r["notes"]))
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--team", default=str(REPO / "TEAM.yaml"))
    p.add_argument("--quiet-minutes", type=int, default=45, help="a started seat silent this long needs attention")
    p.add_argument("--window-hours", type=int, default=24, help="how far back the hook ledgers are read")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-write", action="store_true", help="do not write the report or the history row")
    a = p.parse_args(argv)
    seats = load_seats_module()
    try:
        report = run(Path(a.team), a.quiet_minutes, a.window_hours, not a.no_write)
    except seats.Usage as exc:
        print(f"watchdog: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=1) if a.json else render(report))
    return 1 if report["attention"] else 0


if __name__ == "__main__":
    sys.exit(main())
