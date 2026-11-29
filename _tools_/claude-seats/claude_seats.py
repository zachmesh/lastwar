#!/usr/bin/env python3
"""claude_seats: the Claude Code desktop counterpart of the DSH session relay for this team's seats (owner request 2026-11-26,
OD-20261126-03: the team moves from DSH to visible Claude Code desktop sessions on Claude Haiku 5.5 at xhigh).

It starts a seat as a named Claude Code session in the repository folder, hands it to the Desktop app, and reads a seat back from
what Claude Code itself records, never from a title:

  claude_seats.py list [--json]                         sessions Claude Code reports (`claude agents --json`)
  claude_seats.py inspect --session ID [--json]         one seat: listed, status, model and effort of its last turn, context
  claude_seats.py settings-check [--team TEAM.yaml]     the committed .claude/settings.json against the TEAM.yaml policy
  claude_seats.py shadow list|on SEAT..|off [SEAT..]    seats in shadow mode: the hooks refuse their writes and schedules
  claude_seats.py send --seat KEY --message TEXT        one assignment to a seat no Desktop process holds, headless; prints its reply

Seats are started only through `_tools_/spawn-seat/spawn_seat.py`, which calls `spawn()` (`claude -p --session-id <uuid> --agent
lastwar-<seat>`, the seat's first turn) and then `open_in_desktop()` (`claude --desktop --resume <uuid>`) here when TEAM.yaml
`coordination.execution.harness` is `claude-code`; `_tools_/model-guard/model_guard.py` calls `inspect()` the same way. The agent
file of each seat is generated from TEAM.yaml by `seat_agents.py`.

The model and effort a session really ran are read from its transcript, `~/.claude/projects/<folder slug>/<uuid>.jsonl`:
the last assistant entry's `message.model` and `effort`. A session with no assistant turn yet has no model to read; that is
reported as unreadable, never as a pass. TEAM.yaml keeps the `session-<uuid>` form; the uuid is Claude Code's session id.
`inspect --runtime X` is accepted and ignored, so a caller written for session-relay's inspect can point at this tool.

The `claude` binary is CLAUDE_BIN or `claude` on PATH; the transcript root is CLAUDE_PROJECTS_DIR or ~/.claude/projects
(the tests set both). A seat's claude process gets the environment without ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN, so it uses the
signed-in plan (CLAUDE_SEATS_KEEP_API_KEY=1 keeps them). Output holds ids, names, models and counts: no prompt text, token or URL. Exit 0 ok, 1 a check failed
or the seat cannot be read, 2 a usage error or an unreadable policy.
"""
from __future__ import annotations

import argparse
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
AGENT_PREFIX = "lastwar-"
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


API_KEY_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def seat_env() -> dict:
    """The environment a seat's claude process gets: the owner's, without an API key variable, so the seat runs on the signed-in
    claude.ai plan and never bills an API account by accident (a set ANTHROPIC_API_KEY takes precedence over the login in `-p`).
    CLAUDE_SEATS_KEEP_API_KEY=1 keeps them."""
    env = dict(os.environ)
    if env.get("CLAUDE_SEATS_KEEP_API_KEY") != "1":
        for name in API_KEY_VARS:
            env.pop(name, None)
    return env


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


def state_dir() -> Path:
    """The hooks' state folder (heartbeats, ledgers, shadow.json); the same default and override as the hooks."""
    return Path(os.environ.get("LASTWAR_STATE_DIR") or "~/.claude/lastwar").expanduser()


def roster_keys(team: Path) -> list[str]:
    try:
        seats = (yaml.safe_load(team.read_text(encoding="utf-8")) or {}).get("seats") or []
    except (OSError, yaml.YAMLError) as exc:
        raise Usage(f"cannot read {team}: {type(exc).__name__}")
    return [x["key"] for x in seats if isinstance(x, dict) and x.get("key")]


def shadow_seats() -> list[str]:
    """Seats in shadow mode (read-only until the cutover); the hooks refuse their writes and schedules."""
    try:
        data = json.loads((state_dir() / "shadow.json").read_text(encoding="utf-8"))
        return sorted({x for x in data.get("seats", []) if isinstance(x, str)})
    except (OSError, ValueError, AttributeError):
        return []


def shadow_set(keys: list[str], on: bool, team: Path) -> list[str]:
    """Put seats into shadow mode or take them out (`off` with no key lifts every seat); returns the seats now in shadow mode."""
    known = roster_keys(team)
    bad = [k for k in keys if k not in known]
    if bad:
        raise Usage(f"not a seat in {team.name}: {', '.join(bad)}")
    now = set(shadow_seats())
    now = (now | set(keys)) if on else ((now - set(keys)) if keys else set())
    path = state_dir() / "shadow.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"seats": sorted(now)}) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return sorted(now)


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


class SpawnError(RuntimeError):
    """A start that failed; `session` is the id it was given when the session may exist anyway."""

    def __init__(self, message: str, session: str | None = None):
        super().__init__(message)
        self.session = session


def auth_problem() -> str | None:
    """Why `claude -p` cannot run a seat's first turn right now, or None. `claude auth status` reports loggedIn false when the sign-in
    has expired (the first turn then exits 1 before any session exists). An older CLI without the command, or an answer that is not
    JSON, says nothing and must not block a start."""
    try:
        out = subprocess.run([claude_bin(), "auth", "status"], capture_output=True, text=True, timeout=60,
                             stdin=subprocess.DEVNULL, env=seat_env())
        data = json.loads(out.stdout or "null")
    except (OSError, Usage, ValueError, subprocess.SubprocessError):
        return None
    if isinstance(data, dict) and data.get("loggedIn") is False:
        return "claude is not signed in on this host (run `claude auth login --claudeai`, not --console, which bills the API)"
    return None


def agent_problems(team: Path, seat: str, project=None) -> list[str]:
    """Problems with the seat's committed agent file `.claude/agents/lastwar-<seat>.md`: it must exist and carry the policy model and
    effort. (`seat_agents.py check` compares the whole file with what TEAM.yaml renders.)"""
    policy = load_policy(team)
    path = Path(project or team.resolve().parent) / ".claude" / "agents" / f"lastwar-{seat}.md"
    try:
        head = path.read_text(encoding="utf-8").split("---")[1]
        meta = yaml.safe_load(head) or {}
    except (OSError, IndexError, yaml.YAMLError) as exc:
        return [f"{path.name} unreadable: {type(exc).__name__}"]
    out = []
    for key in ("model", "effort"):
        if meta.get(key) != policy[key]:
            out.append(f"agent file {key} {meta.get(key)} (policy {policy[key]})")
    return out


BYPASS_MODE, OPERATOR_MODE = "bypassPermissions", "auto"


def seat_permission_mode(seat, shadow: bool = False) -> str:
    """The permission mode a seat's claude process starts in (owner order 2026-11-29 19:50Z): bypassPermissions for every seat but the
    operator, which keeps auto because it alone sends input to the game. A shadow seat, and a start with no seat, keep auto too: a
    shadow seat's read-only Bash rests on the auto check. The hooks and the deny rules hold in either mode."""
    if not seat or seat == "operator" or shadow or seat in shadow_seats():
        return OPERATOR_MODE
    return BYPASS_MODE


def spawn(title: str, prompt: str, workspace: Path, policy: dict, seat: str | None = None, permission_mode: str | None = None,
          timeout: int = 900) -> str:
    """Create one seat's long-lived Claude Code session with the policy model and effort fixed; returns session-<uuid>.

    `claude -p --session-id <uuid> --agent lastwar-<seat> --name TITLE ...` runs the seat's first turn (its bootstrap prompt) in the
    workspace and exits, leaving a resumable session under the id given here, so the id is known without reading any listing.
    (`--bg` ignores --session-id and the session it makes is not shown in the Desktop sidebar.) `open_in_desktop` then hands the
    session to the Desktop app. A start that fails or times out raises SpawnError, carrying the id when the session may exist.
    The prompt follows `--`: a bootstrap file starts with the frontmatter line `---`, which claude would read as an unknown option."""
    problem = auth_problem()
    if problem:
        raise SpawnError(problem)
    sid = str(uuid.uuid4())
    permission_mode = permission_mode or seat_permission_mode(seat)
    cmd = [claude_bin(), "-p", "--session-id", sid, "--name", title, "--model", policy["model"], "--effort", policy["effort"],
           "--permission-mode", permission_mode] + (["--agent", f"{AGENT_PREFIX}{seat}"] if seat else []) + ["--", prompt]
    try:
        out = subprocess.run(cmd, cwd=str(workspace), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                             env=seat_env())
    except subprocess.TimeoutExpired:
        raise SpawnError(f"the first turn did not finish within {timeout} s", f"session-{sid}")
    except (OSError, subprocess.SubprocessError) as exc:
        raise SpawnError(f"claude did not start: {type(exc).__name__}")
    if out.returncode != 0:
        said = " ".join((out.stderr.strip() or out.stdout.strip()).replace(prompt, "[prompt]").split())[:120]
        raise SpawnError(f"claude exited {out.returncode}" + (f": {said}" if said else ""), f"session-{sid}")
    return f"session-{sid}"


class SendError(RuntimeError):
    """A headless delivery that did not come back with the seat's reply."""


def seat_session(team: Path, seat: str) -> str:
    """The bare session id TEAM.yaml holds for a seat."""
    try:
        seats = (yaml.safe_load(team.read_text(encoding="utf-8")) or {}).get("seats") or []
    except (OSError, yaml.YAMLError) as exc:
        raise Usage(f"cannot read {team}: {type(exc).__name__}")
    row = next((x for x in seats if isinstance(x, dict) and x.get("key") == seat), None)
    if row is None:
        raise Usage(f"not a seat in {team.name}: {seat}")
    if not row.get("session_id"):
        raise Usage(f"{seat} has no session_id in {team.name} (pass --session)")
    return bare(row["session_id"])


def transcript_cwd(path: Path):
    """The folder a session was started in, from the first transcript row that names an existing one: a resume only finds the session
    when it runs there, because Claude Code keeps sessions per folder."""
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for number, line in enumerate(handle):
                if number > 50:
                    break
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("cwd"), str) and Path(row["cwd"]).is_dir():
                    return Path(row["cwd"])
    except OSError:
        pass
    return None


def deliver(seat: str, message: str, team: Path, session=None, timeout: int = 600, workspace=None) -> dict:
    """Give a seat one assignment when no Desktop process holds it, and return its reply.

    Desktop keeps only a few seat processes alive and drops idle ones, and a cross-session message to a seat with no process fails at
    once. This resumes the seat's own session headless (`claude -p --resume <uuid> --agent lastwar-<seat>`, the policy model and effort
    fixed) and returns the reply of that turn. A seat that a process holds (listed by `claude agents`) is never resumed here: a second
    writer to one transcript is worse than no delivery, so the result is {"sent": False, "reason": "live" or "busy"} and the caller
    uses the SendMessage tool (live) or tries again later (busy)."""
    policy = load_policy(team)
    sid = bare(session) if session else seat_session(team, seat)
    row = next((r for r in agents() if r.get("sessionId") == sid), None)
    if row is not None:
        return {"sent": False, "session": f"session-{sid}", "reason": "busy" if row.get("status") == "busy" else "live",
                "status": row.get("status"), "name": row.get("name")}
    problem = auth_problem()
    if problem:
        raise Usage(problem)
    path = find_transcript(sid)
    cwd = Path(workspace) if workspace else ((transcript_cwd(path) if path else None) or team.resolve().parent)
    cmd = [claude_bin(), "-p", "--resume", sid, "--agent", f"{AGENT_PREFIX}{seat}", "--model", policy["model"], "--effort", policy["effort"],
           "--permission-mode", seat_permission_mode(seat), "--output-format", "json", "--", message]
    try:
        out = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                             env=seat_env())
    except subprocess.TimeoutExpired:
        raise SendError(f"no reply within {timeout} s")
    except (OSError, subprocess.SubprocessError) as exc:
        raise SendError(f"claude did not start: {type(exc).__name__}")
    try:
        data = json.loads(out.stdout or "null")
    except ValueError:
        data = None
    if isinstance(data, list):
        data = next((x for x in reversed(data) if isinstance(x, dict) and x.get("type") == "result"), None)
    if out.returncode != 0 or not isinstance(data, dict) or data.get("is_error"):
        said = out.stderr.strip() or (str((data or {}).get("result") or "") if isinstance(data, dict) else out.stdout.strip())
        said = " ".join(said.replace(message, "[message]").split())[:120]
        raise SendError(f"claude exited {out.returncode}" + (f": {said}" if said else ""))
    if data.get("session_id") not in (None, sid):
        raise SendError("the reply came from another session")
    return {"sent": True, "session": f"session-{sid}", "reply": str(data.get("result") or "").strip()}


def _drain(fd: int) -> str:
    """What the process wrote to its terminal, without escape codes, as one short line."""
    chunks = []
    try:
        while select.select([fd], [], [], 0.2)[0]:
            data = os.read(fd, 4096)
            if not data:
                break
            chunks.append(data)
    except OSError:                                                   # Linux: EIO once the slave side is closed
        pass
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", b"".join(chunks).decode("utf-8", "replace"))
    return " ".join(text.split())[:120]


def open_in_desktop(session_id: str, workspace: Path, wait: float = 20.0) -> tuple[bool, str]:
    """Hand the session to the Claude Desktop app (`claude --desktop --resume <uuid>`), which shows it in the sidebar.

    `claude --desktop` refuses to run when its output is redirected ("can't run non-interactively"), so it gets a pseudo-terminal.
    The command may return at once or stay up while the app holds the session, so it runs detached: exit 0 within `wait` seconds is
    opened, a non-zero exit is not (with the first words it printed), and still running after `wait` seconds is reported as started
    and left running (it keeps its terminal until this process ends)."""
    sid = bare(session_id)
    try:
        master, slave = pty.openpty()
    except OSError as exc:
        return False, f"{type(exc).__name__}"
    try:
        proc = subprocess.Popen([claude_bin(), "--desktop", "--resume", sid], cwd=str(workspace), stdin=slave, stdout=slave,
                                stderr=slave, start_new_session=True, env=seat_env())
    except (OSError, Usage) as exc:
        os.close(master)
        os.close(slave)
        return False, f"{type(exc).__name__}"
    try:
        code = proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        os.close(slave)
        return True, "started, still running"
    # The parent keeps its copy of the slave open until the output is read: on macOS a pty whose slave side is fully closed
    # discards what the child wrote, so the reason for a failed handoff would be lost.
    said = _drain(master)
    os.close(slave)
    os.close(master)
    if code == 0:
        return True, "opened"
    return False, f"exited {code}" + (f": {said}" if said else "")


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
    s = sub.add_parser("shadow", help="list, or put seats into or out of shadow mode (read-only: no writes, no schedules)")
    s.add_argument("action", choices=["list", "on", "off"])
    s.add_argument("seats", nargs="*", help="seat keys; `off` with none lifts every seat")
    s.add_argument("--team", default=str(REPO / "TEAM.yaml"))
    s = sub.add_parser("send", help="give a seat no Desktop process holds one assignment, headless, and print its reply")
    s.add_argument("--seat", required=True)
    s.add_argument("--message", required=True)
    s.add_argument("--session", help="the session id (default: the seat's session_id in TEAM.yaml)")
    s.add_argument("--team", default=str(REPO / "TEAM.yaml"))
    s.add_argument("--timeout", type=int, default=600, help="seconds the seat's turn may take (600)")
    s.add_argument("--json", action="store_true")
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
        if a.cmd == "shadow":
            if a.action == "on" and not a.seats:
                raise Usage("shadow on needs at least one seat key")
            now = shadow_seats() if a.action == "list" else shadow_set(a.seats, a.action == "on", Path(a.team))
            print("shadow: " + (", ".join(now) if now else "none"))
            return 0
        if a.cmd == "send":
            result = deliver(a.seat, a.message, Path(a.team), session=a.session, timeout=a.timeout)
            if a.json:
                print(json.dumps(result))
            elif result["sent"]:
                print(result["reply"])
            if not result["sent"]:
                how = ("use the SendMessage tool to its Desktop session" if result["reason"] == "live"
                       else "its turn is running: try again later")
                print(f"claude_seats: {a.seat} is held by a Desktop process ({result['status']}); nothing sent; {how}", file=sys.stderr)
                return 3
            return 0
        problems = settings_check(Path(a.team))
        for line in problems:
            print(f"claude_seats: {line}", file=sys.stderr)
        return 1 if problems else 0
    except SendError as exc:
        print(f"claude_seats: {exc}", file=sys.stderr)
        return 1
    except Usage as exc:
        if getattr(a, "json", False) and a.cmd == "inspect":
            print(json.dumps({"error": str(exc), "session": a.session}))
        print(f"claude_seats: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
