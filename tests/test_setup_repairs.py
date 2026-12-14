"""Launch-audit bugs: `doctor --fix` / `setup` must actually rewrite stale Claude Code hooks, and
`setup --strict` must take effect on an existing install."""
from __future__ import annotations

import json

import pytest

from engrim import cli
from engrim.cli import main

DEAD = "/nonexistent/old/bin/engrim"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    (h / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.delenv("ENGRIM_STRICT", raising=False)
    monkeypatch.delenv("ENGRIM_GATE", raising=False)
    monkeypatch.setattr(cli, "_verify_hook_bin", lambda _bin: None)
    exe = tmp_path / "bin" / "engrim"            # the "current" engrim: exists on disk
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setattr(cli.shutil, "which", lambda name: str(exe) if name == "engrim" else None)
    return h


def _settings(home):
    return home / ".claude" / "settings.json"


def _write(home, data):
    _settings(home).write_text(json.dumps(data), encoding="utf-8")


def _read(home):
    return json.loads(_settings(home).read_text(encoding="utf-8"))


def _cmds(data, event):
    return [h["command"] for g in data["hooks"].get(event, []) for h in g["hooks"]]


def _stale_install():
    hooks = {
        "SessionStart": f'"{DEAD}" hook 2>/dev/null || engrim hook 2>/dev/null || true',
        "SessionEnd": f'"{DEAD}" sync --claude >/dev/null 2>&1 || true',
        "Stop": f'"{DEAD}" log --hook 2>/dev/null || true',
        "UserPromptSubmit": f'"{DEAD}" assist 2>/dev/null || true',
    }
    return {"hooks": {e: [{"hooks": [{"type": "command", "command": c}]}] for e, c in hooks.items()},
            "statusLine": {"type": "command", "command": f'"{DEAD}" statusline'}}


def _setup(tmp_path, home, *extra):
    main(["--db", str(tmp_path / "m.db"), "setup", "--claude", "--no-claude-md",
          "--settings", str(_settings(home)), *extra])


def test_setup_rewrites_hooks_whose_binary_is_gone(tmp_path, home, capsys):
    _write(home, _stale_install())
    _setup(tmp_path, home)
    data = _read(home)
    for event in ("SessionStart", "SessionEnd", "Stop", "UserPromptSubmit"):
        cmds = _cmds(data, event)
        assert len(cmds) == 1, event                 # replaced, not duplicated
        assert DEAD not in cmds[0] and cli._cmd_bin_ok(cmds[0])[0], event
    assert DEAD not in data["statusLine"]["command"]


def test_setup_leaves_working_and_foreign_hooks_alone(tmp_path, home, capsys):
    _setup(tmp_path, home)                           # a healthy install
    data = _read(home)
    data["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "my-script.sh"}]})
    _write(home, data)
    before = _settings(home).read_text(encoding="utf-8")
    _setup(tmp_path, home)
    assert _settings(home).read_text(encoding="utf-8") == before


def test_setup_strict_upgrades_an_existing_install(tmp_path, home, capsys):
    _setup(tmp_path, home)
    assert "--strict" not in _cmds(_read(home), "Stop")[0]
    _setup(tmp_path, home, "--strict")
    stop = _cmds(_read(home), "Stop")
    assert len(stop) == 1 and "log --hook --strict" in stop[0]
    # ...and a plain re-run (what `doctor --fix` does) never turns the gate back off.
    _setup(tmp_path, home)
    assert "--strict" in _cmds(_read(home), "Stop")[0]


def _doctor(tmp_path, *extra):
    main(["--db", str(tmp_path / "m.db"), "doctor", "-p", "/proj", *extra])


def test_doctor_fix_repairs_stale_claude_hooks(tmp_path, home, capsys):
    _write(home, _stale_install())
    try:
        _doctor(tmp_path, "--fix")
    except SystemExit:
        pass
    assert DEAD not in _settings(home).read_text(encoding="utf-8")
    capsys.readouterr()
    try:
        _doctor(tmp_path, "--json")
    except SystemExit:
        pass
    issues = json.loads(capsys.readouterr().out)["issues"]
    assert not [i for i in issues if "Claude" in i], issues


def test_doctor_fix_does_not_claim_success_when_issues_remain(tmp_path, home, capsys, monkeypatch):
    _write(home, _stale_install())
    monkeypatch.setattr(cli, "_setup_claude", lambda *a, **k: None)   # a repair that does nothing
    with pytest.raises(SystemExit) as e:
        _doctor(tmp_path, "--fix")
    out = capsys.readouterr().out
    assert e.value.code == 1
    assert "All detected issues were automatically repaired" not in out
    assert "these issues remain" in out
