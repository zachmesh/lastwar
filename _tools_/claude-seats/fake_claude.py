#!/usr/bin/env python3
"""A stand-in for the `claude` command in the claude-seats, spawn-seat and model-guard tests.

`agents --json` prints the sessions in FAKE_CLAUDE_STATE. `-p ... --session-id ID` (a seat's first turn) records its arguments and,
unless FAKE_CLAUDE_MODE says otherwise, writes one assistant turn into the transcript under CLAUDE_PROJECTS_DIR with the model and
effort it was given, under the id it was given. `--desktop --resume ID` records the handoff.

FAKE_CLAUDE_MODE: ok, drift (a turn on another model), no-turn (no transcript), start-fails (exit 3), agents-broken, desktop-fails
(the handoff exits 1), desktop-hangs (the handoff stays up for 3 s), no-session-id (ignores --session-id like `--bg` does), logged-out
(`auth status` says loggedIn false and starts print the expired-sign-in error), auth-unknown (`auth status` is not JSON). `-p --resume ID`
(a headless delivery) answers one JSON result; resume-fails (exit 1), resume-error (is_error true), resume-other-session, resume-array
(the result is the last item of a list). A prompt that starts with `-` and does not follow `--` is refused as an unknown option, as the real CLI does.
"""
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

STATE = Path(os.environ["FAKE_CLAUDE_STATE"])
MODE = os.environ.get("FAKE_CLAUDE_MODE", "ok")


def load():
    return json.loads(STATE.read_text()) if STATE.exists() else {"calls": [], "agents": []}


def main(argv):
    state = load()
    if argv[:1] == ["agents"]:
        if MODE == "agents-broken":
            print("not json")
            return 0
        print(json.dumps(state["agents"]))
        return 0
    if argv[:2] == ["auth", "status"]:
        print("not json" if MODE == "auth-unknown" else json.dumps({"loggedIn": MODE != "logged-out",
                                                                      "authMethod": "none" if MODE == "logged-out" else "claude.ai"}))
        return 0
    if "--desktop" in argv:
        state["calls"].append({"desktop": argv[argv.index("--resume") + 1], "cwd": os.getcwd(), "tty": os.isatty(1)})
        STATE.write_text(json.dumps(state))
        if not os.isatty(1):                                          # like the real CLI: no redirected output
            print("claude --desktop can't run non-interactively (redirected output)", file=sys.stderr)
            return 1
        if MODE == "desktop-fails":
            print("desktop refused", file=sys.stderr)
            return 1
        if MODE == "desktop-hangs":
            time.sleep(3)
        return 0
    if "--resume" in argv and "-p" in argv:                                # a headless delivery to an existing session
        sid = argv[argv.index("--resume") + 1]
        state["calls"].append({"resume": sid, "argv": argv[:-1], "prompt_chars": len(argv[-1]), "cwd": os.getcwd(),
                               "api_key_in_env": any(k in os.environ for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"))})
        STATE.write_text(json.dumps(state))
        if MODE == "resume-fails":
            print("Error: no conversation found with session ID " + sid + " " + argv[-1], file=sys.stderr)
            return 1
        reply = {"type": "result", "subtype": "success", "is_error": MODE == "resume-error", "session_id": sid,
                 "result": "STATUS: done\nARTIFACT: none\nMEASUREMENT: 1\nNEXT: wait"}
        if MODE == "resume-error":
            reply["result"] = "Credit balance is too low " + argv[-1]
        if MODE == "resume-other-session":
            reply["session_id"] = str(uuid.uuid4())
        print(json.dumps([{"type": "system"}, reply] if MODE == "resume-array" else reply))
        return 0
    if argv[-1].startswith("-") and argv[-2:-1] != ["--"]:                 # like the real CLI: a prompt that looks like an option
        print(f"error: unknown option '{argv[-1][:12]}'", file=sys.stderr)
        return 1
    opts = dict(zip(argv[0::1], argv[1::1]))
    state["calls"].append({"argv": argv[:-1], "prompt_chars": len(argv[-1]), "cwd": os.getcwd(),
                           "api_key_in_env": any(k in os.environ for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"))})
    if MODE in ("start-fails", "logged-out"):
        STATE.write_text(json.dumps(state))
        print("Failed to authenticate: OAuth session expired and could not be refreshed", file=sys.stderr)
        return 3
    sid = opts.get("--session-id") if MODE != "no-session-id" else None
    sid = sid or str(uuid.uuid4())
    model, effort = opts["--model"], opts["--effort"]
    if MODE == "drift":
        model, effort = "claude-opus-5-5", "medium"
    state["agents"].append({"pid": 1, "cwd": os.getcwd(), "kind": "interactive", "startedAt": 0, "sessionId": sid,
                            "name": opts["--name"], "status": "idle"})
    if MODE != "no-turn":
        folder = Path(os.environ["CLAUDE_PROJECTS_DIR"]) / re.sub(r"[^A-Za-z0-9]", "-", str(Path.cwd().resolve()))
        folder.mkdir(parents=True, exist_ok=True)
        row = {"type": "assistant", "sessionId": sid, "effort": effort, "timestamp": "2026-11-26T21:00:00.000Z",
               "message": {"model": model, "usage": {"input_tokens": 10, "cache_read_input_tokens": 90000, "output_tokens": 5}}}
        (folder / f"{sid}.jsonl").write_text('{"type":"user"}\nnot json\n' + json.dumps(row) + "\n")
    STATE.write_text(json.dumps(state))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
