#!/usr/bin/env python3
"""claude_seats: the Claude Code desktop counterpart of the DSH session relay for this team's seats (owner request 2026-11-26,
OD-20261126-03: the team moves from DSH to visible Claude Code desktop sessions on Claude Haiku 5.5 at xhigh).

It starts a seat as a named Claude Code session in the repository folder and reads a seat back from what Claude Code itself
records, never from a title:

  claude_seats.py list [--json]                         sessions Claude Code reports (`claude agents --json`)
  claude_seats.py inspect --session ID [--json]         one seat: listed, status, model and effort of its last turn, context
  claude_seats.py settings-check [--team TEAM.yaml]     the committed .claude/settings.json against the TEAM.yaml policy

Seats are started only through `_tools_/spawn-seat/spawn_seat.py`, which calls `spawn()` here when TEAM.yaml
`coordination.execution.harness` is `claude-code`; `_tools_/model-guard/model_guard.py` calls `inspect()` the same way.

The model and effort a session really ran are read from its transcript, `~/.claude/projects/<folder slug>/<uuid>.jsonl`:
the last assistant entry's `message.model` and `effort`. A session with no assistant turn yet has no model to read; that is
reported as unreadable, never as a pass. TEAM.yaml keeps the `session-<uuid>` form; the uuid is Claude Code's session id.
`inspect --runtime X` is accepted and ignored, so a caller written for session-relay's inspect can point at this tool.

The `claude` binary is CLAUDE_BIN or `claude` on PATH; the transcript root is CLAUDE_PROJECTS_DIR or ~/.claude/projects
(the tests set both). Output holds ids, names, models and counts: no prompt text, token or URL. Exit 0 ok, 1 a check failed
or the seat cannot be read, 2 a usage error or an unreadable policy.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CONTEXT_WINDOW = 1_000_000          # Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5 all have a 1M window
SID = re.compile(r"^(session-)?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$")


class Usage(Exception):
    pass


def bare(session_id: str) -> str:
    m = SID.match(str(session_id or "").strip())
    if not m:
        raise Usage(f"not a session id: {str(session_id)[:60]!r}")
    return m.group(2)


def claude_bin() -> str:
    found = os.environ.get("CLAUDE_BIN") or shutil.which("claude")
    if not found:
        raise Usage("the claude command was not found (set CLAUDE_BIN)")
    return found


def projects_dir() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECTS_DIR") or "~/.claude/projects").expanduser()


def slug(folder) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(Path(folder).expanduser().resolve()))


def load_policy(team: Path) -> dict:
    try:
        data = yaml.safe_load(team.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise Usage(f"cannot read {team}: {type(exc).__name__}")
    execution = (data.get("coordination") or {}).get("execution") or {}
    policy = {k: execution.get(f"approved_{k}") for k in ("model", "effort")}
    missing = [f"approved_{k}" for k, v in policy.items() if not (isinstance(v, str) and v.strip())]
    if missing:
        raise Usage(f"{team} lacks coordination.execution.{', '.join(missing)}")
    policy = {k: v.strip() for k, v in policy.items()}
    policy["harness"] = str(execution.get("harness") or "dsh").strip()
    return policy


def agents() -> list[dict]:
    """Every session Claude Code reports on this host; an unreadable list is an error, not an empty team."""
    try:
        out = subprocess.run([claude_bin(), "agents", "--json"], capture_output=True, text=True, timeout=60)
        rows = json.loads(out.stdout or "null")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Usage(f"claude agents could not be read: {type(exc).__name__}")
    if not isinstance(rows, list):
        raise Usage("claude agents returned no list")
    return [r for r in rows if isinstance(r, dict)]


def find_transcript(sid: str, cwd=None):
    root = projects_dir()
    if cwd:
        path = root / slug(cwd) / f"{sid}.jsonl"
        if path.is_file():
            return path
    hits = sorted(root.glob(f"*/{sid}.jsonl")) if root.is_dir() else []      # home-glob: ok one named root, one level
    return hits[0] if hits else None


def read_transcript(path: Path) -> dict:
    """Model, effort, turns, last event and context size from a transcript; malformed lines are skipped, not fatal."""
    view = {"turns": 0, "model": {}, "last_event_ms": None, "context": {}}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return view
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("type") != "assistant" or row.get("isSidechain"):
            continue
        msg = row.get("message") or {}
        view["turns"] += 1
        if msg.get("model"):
            view["model"] = {"model": msg.get("model"), "reasoningEffort": row.get("effort")}
        stamp = row.get("timestamp")
        if isinstance(stamp, str):
            view["last_event_iso"] = stamp
        usage = msg.get("usage") or {}
        tokens = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                                                       "output_tokens"))
        if tokens:
            view["context"] = {"projectedTokens": tokens, "contextWindow": CONTEXT_WINDOW}
    if view.get("last_event_iso"):
        from datetime import datetime
        try:
            view["last_event_ms"] = int(datetime.fromisoformat(view["last_event_iso"].replace("Z", "+00:00")).timestamp() * 1000)
        except ValueError:
            pass
    return view


def inspect(session_id: str, rows=None) -> dict:
    sid = bare(session_id)
    rows = agents() if rows is None else rows
    row = next((r for r in rows if r.get("sessionId") == sid), None)
    path = find_transcript(sid, (row or {}).get("cwd"))
    view = read_transcript(path) if path else {"turns": 0, "model": {}, "last_event_ms": None, "context": {}}
    view.update({"session": f"session-{sid}", "listed": row is not None, "name": (row or {}).get("name"),
                 "status": (row or {}).get("status"), "kind": (row or {}).get("kind"),
                 "running": (row or {}).get("status") == "busy", "transcript": path is not None})
    view.pop("last_event_iso", None)
    return view


def drift(view: dict, policy: dict) -> list[str]:
    model = view.get("model") or {}
    if not model.get("model"):
        return ["unreadable"]
    out = []
    if model.get("model") != policy["model"]:
        out.append(f"model {model.get('model')}")
    if model.get("reasoningEffort") != policy["effort"]:
        out.append(f"effort {model.get('reasoningEffort')}")
    return out


def settings_check(team: Path, project=None) -> list[str]:
    """Problems with the committed project settings: Claude Code reads them at every session start in the folder."""
    policy = load_policy(team)
    path = Path(project or team.resolve().parent) / ".claude" / "settings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{path.name} unreadable: {type(exc).__name__}"]
    out = []
    if data.get("model") != policy["model"]:
        out.append(f"settings model {data.get('model')} (policy {policy['model']})")
    if data.get("effortLevel") != policy["effort"]:
        out.append(f"settings effortLevel {data.get('effortLevel')} (policy {policy['effort']})")
    return out


def spawn(title: str, prompt: str, workspace: Path, policy: dict, permission_mode: str = "auto") -> str:
    """Start one background Claude Code session for a seat with the policy model and effort fixed; returns session-<uuid>.

    Claude 2.1.x ignores --session-id together with --bg (the session gets its own id), so the id is read back from the
    session listing by the title given to it, the newest match. A start with no matching session is an error."""
    cmd = [claude_bin(), "--bg", "--name", title, "--model", policy["model"], "--effort", policy["effort"],
           "--permission-mode", permission_mode, prompt]
    try:
        out = subprocess.run(cmd, cwd=str(workspace), capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"claude did not start: {type(exc).__name__}")
    if out.returncode != 0:
        raise RuntimeError(f"claude exited {out.returncode}")
    matches = [r for r in agents() if r.get("name") == title and SID.match(str(r.get("sessionId") or ""))]
    if not matches:
        raise RuntimeError("the new session is not in the listing")
    newest = max(matches, key=lambda r: r.get("startedAt") or 0)
    return f"session-{newest['sessionId']}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("inspect")
    s.add_argument("--session", required=True)
    s.add_argument("--runtime", default="", help="accepted and ignored (session-relay compatibility)")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("settings-check")
    s.add_argument("--team", default=str(REPO / "TEAM.yaml"))
    a = p.parse_args(argv)
    try:
        if a.cmd == "list":
            rows = agents()
            if a.json:
                print(json.dumps(rows, indent=1))
            else:
                for r in rows:
                    print(f"{str(r.get('sessionId'))[:8]}  {str(r.get('status')):<8} {str(r.get('kind')):<12} {r.get('name')}")
            return 0
        if a.cmd == "inspect":
            view = inspect(a.session)
            if a.json:
                print(json.dumps(view))
            else:
                m = view.get("model") or {}
                print(f"{view['session']} listed={view['listed']} status={view['status']} turns={view['turns']} "
                      f"model={m.get('model')}/{m.get('reasoningEffort')}")
            return 0 if view.get("model") else 1
        problems = settings_check(Path(a.team))
        for line in problems:
            print(f"claude_seats: {line}", file=sys.stderr)
        return 1 if problems else 0
    except Usage as exc:
        if getattr(a, "json", False) and a.cmd == "inspect":
            print(json.dumps({"error": str(exc), "session": a.session}))
        print(f"claude_seats: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
