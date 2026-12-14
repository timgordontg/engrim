"""One-time 'checkpoint saved, safe to /clear' prompt from the Claude Code Stop hook."""
from __future__ import annotations

import io
import json

import pytest

from engrim import cli
from engrim.cli import CLEAR_PROMPT_TURNS, main

PROJECT = "/test/clearproj"
SESSION = "sess-clear-1"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("ENGRIM_CLEAR_PROMPT_TURNS", raising=False)
    monkeypatch.delenv("ENGRIM_STRICT", raising=False)
    monkeypatch.delenv("ENGRIM_GATE", raising=False)
    monkeypatch.delenv("ENGRIM_PROJECT", raising=False)


class Session:
    """A growing Claude transcript plus the Stop hook that ingests it."""

    def __init__(self, tmp_path, monkeypatch, capsys, session=SESSION):
        self.db = str(tmp_path / "memory.db")
        self.path = tmp_path / f"{session}.jsonl"
        self.path.write_text("", encoding="utf-8")
        self.session = session
        self.n = 0
        self.mp, self.capsys = monkeypatch, capsys

    def turn(self, prompt="plain note about the work", extra_user_rows=0):
        """Append one user prompt (plus optional non-prompt user rows) and an assistant reply."""
        rows = []
        self.n += 1
        rows.append({"type": "user", "uuid": f"{self.session}-u{self.n}",
                     "sessionId": self.session, "timestamp": f"2026-12-13T10:{self.n % 60:02d}:00",
                     "message": {"content": prompt}})
        for i in range(extra_user_rows):   # tool results / host-injected blocks: not user turns
            rows.append({"type": "user", "uuid": f"{self.session}-x{self.n}-{i}",
                         "sessionId": self.session,
                         "message": {"content": [{"type": "tool_result", "content": "ok"}]}})
            rows.append({"type": "user", "uuid": f"{self.session}-c{self.n}-{i}",
                         "sessionId": self.session,
                         "message": {"content": "<command-name>/status</command-name>"}})
        rows.append({"type": "assistant", "uuid": f"{self.session}-a{self.n}",
                     "sessionId": self.session,
                     "message": {"content": [{"type": "text", "text": "Ok, noted."}]}})
        with open(self.path, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    def stop(self, *extra) -> str:
        """Run the Stop hook; return its stdout."""
        self.capsys.readouterr()
        payload = {"session_id": self.session, "transcript_path": str(self.path)}
        self.mp.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        main(["--db", self.db, "log", "--hook", "-p", PROJECT, *extra])
        return self.capsys.readouterr().out

    def run(self, turns, *extra, **kw) -> list[str]:
        """Do `turns` turns, each followed by a Stop hook; return the non-empty outputs."""
        outs = []
        for _ in range(turns):
            self.turn(**kw)
            out = self.stop(*extra)
            if out.strip():
                outs.append(out)
        return outs


def _msg(out: str) -> str:
    return json.loads(out)["systemMessage"]


def test_default_threshold_is_70():
    assert CLEAR_PROMPT_TURNS == 70


def test_prompt_shows_once_at_threshold(tmp_path, monkeypatch, capsys):
    s = Session(tmp_path, monkeypatch, capsys)
    assert s.run(4, "--clear-prompt-turns", "5") == []      # below threshold: silent
    s.turn()
    out = s.stop("--clear-prompt-turns", "5")               # 5th turn: the one line
    msg = _msg(out)
    assert "safe to /clear" in msg and "checkpoint saved" in msg and "(5 turns)" in msg
    assert "\n" not in msg
    assert s.run(10, "--clear-prompt-turns", "5") == []     # never again this session


def test_default_70_turns(tmp_path, monkeypatch, capsys):
    s = Session(tmp_path, monkeypatch, capsys)
    assert s.run(69) == []
    s.turn()
    assert "(70 turns)" in _msg(s.stop())


def test_env_var_sets_threshold(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ENGRIM_CLEAR_PROMPT_TURNS", "3")
    s = Session(tmp_path, monkeypatch, capsys)
    outs = s.run(3)
    assert len(outs) == 1 and "(3 turns)" in _msg(outs[0])


def test_flag_beats_env(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ENGRIM_CLEAR_PROMPT_TURNS", "2")
    s = Session(tmp_path, monkeypatch, capsys)
    assert s.run(3, "--clear-prompt-turns", "4") == []
    s.turn()
    assert "(4 turns)" in _msg(s.stop("--clear-prompt-turns", "4"))


@pytest.mark.parametrize("value", ["0", "-5"])
def test_zero_or_negative_turns_it_off(tmp_path, monkeypatch, capsys, value):
    monkeypatch.setenv("ENGRIM_CLEAR_PROMPT_TURNS", value)
    s = Session(tmp_path, monkeypatch, capsys)
    assert s.run(8) == []


def test_bad_env_value_falls_back_to_default(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ENGRIM_CLEAR_PROMPT_TURNS", "lots")
    s = Session(tmp_path, monkeypatch, capsys)
    assert s.run(5) == []          # default 70, not a crash and not "fire at once"


def test_tool_rows_and_host_blocks_are_not_turns(tmp_path, monkeypatch, capsys):
    s = Session(tmp_path, monkeypatch, capsys)
    # 3 real prompts with lots of tool/host rows around them: still 3 turns, not ~15.
    assert s.run(3, "--clear-prompt-turns", "4", extra_user_rows=2) == []
    s.turn()
    assert "(4 turns)" in _msg(s.stop("--clear-prompt-turns", "4"))


def test_not_shown_while_decisions_are_uncaptured(tmp_path, monkeypatch, capsys):
    s = Session(tmp_path, monkeypatch, capsys)
    s.turn("We decided to switch the cache to Redis going forward instead of memcached.")
    assert s.run(5, "--clear-prompt-turns", "3") == []      # not safe yet: no prompt
    # Capturing it makes it safe; the prompt then shows on the next checkpoint.
    main(["--db", s.db, "add", "-p", PROJECT, "-t", "decision",
          "-s", "switch the cache to Redis going forward instead of memcached"])
    s.turn()
    assert "safe to /clear" in _msg(s.stop("--clear-prompt-turns", "3"))


def test_once_per_session_not_once_ever(tmp_path, monkeypatch, capsys):
    a = Session(tmp_path, monkeypatch, capsys, session="sess-a")
    assert len(a.run(4, "--clear-prompt-turns", "2")) == 1
    b = Session(tmp_path, monkeypatch, capsys, session="sess-b")
    assert len(b.run(4, "--clear-prompt-turns", "2")) == 1


def test_no_prompt_when_nothing_was_saved(tmp_path, monkeypatch, capsys):
    s = Session(tmp_path, monkeypatch, capsys)
    for _ in range(5):
        s.turn()
    # Something else (the SessionStart catch-up) already logged all 5 turns...
    main(["--db", s.db, "log", "-p", PROJECT, "--from-transcript", str(s.path),
          "--session", SESSION])
    # ...so this Stop saves nothing new: no checkpoint, no prompt.
    assert s.stop("--clear-prompt-turns", "5") == ""
    s.turn()
    assert "(6 turns)" in _msg(s.stop("--clear-prompt-turns", "5"))


def test_hook_never_clears(tmp_path, monkeypatch, capsys):
    """The output is only a message for the user: no other hook fields, nothing that acts."""
    s = Session(tmp_path, monkeypatch, capsys)
    outs = s.run(2, "--clear-prompt-turns", "2")
    assert len(outs) == 1
    body = json.loads(outs[0])
    assert set(body) == {"systemMessage"}
    assert "/clear" in body["systemMessage"]


def _setup_claude(tmp_path, monkeypatch, settings):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    # setup shells out to the real engrim launcher, which a temp HOME breaks
    monkeypatch.setattr(cli, "_verify_hook_bin", lambda _bin: None)
    path = home / ".claude" / "settings.json"
    if settings is not None:
        path.write_text(json.dumps(settings), encoding="utf-8")
    main(["--db", str(tmp_path / "m.db"), "setup", "--claude", "--no-claude-md",
          "--settings", str(path)])
    return json.loads(path.read_text(encoding="utf-8"))


def _stop_cmds(settings):
    return [h["command"] for g in settings["hooks"]["Stop"] for h in g["hooks"]]


def test_setup_keeps_stop_hook_stdout(tmp_path, monkeypatch, capsys):
    cmds = _stop_cmds(_setup_claude(tmp_path, monkeypatch, None))
    assert len(cmds) == 1
    assert "log --hook 2>/dev/null" in cmds[0]
    assert " >/dev/null" not in cmds[0] and "2>&1" not in cmds[0]   # stdout reaches Claude Code


def test_setup_upgrades_old_stop_hook(tmp_path, monkeypatch, capsys):
    exe = tmp_path / "bin" / "engrim"          # a binary that exists, so only the old form is wrong
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    old = f"{exe} log --hook >/dev/null 2>&1 || engrim log --hook >/dev/null 2>&1 || true"
    other = "my-own-script >/dev/null 2>&1"
    settings = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": old},
                                              {"type": "command", "command": other}]}]}}
    cmds = _stop_cmds(_setup_claude(tmp_path, monkeypatch, settings))
    assert len(cmds) == 2 and cmds[1] == other
    assert "log --hook 2>/dev/null ||" in cmds[0] and "2>&1" not in cmds[0]
    assert "updated Stop hook" in capsys.readouterr().out
