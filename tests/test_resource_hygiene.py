"""Resource hygiene tests for doctor Claude Code checks and AGY hook paths."""
from __future__ import annotations

import gc
import io
import json
import subprocess
import sys
import time
import warnings
import weakref

import pytest

from engrim.adapters import agy as agy_adapter
from engrim.adapters.agy import handle_boot
from engrim.cli import add_memory, build_parser, cmd_doctor, connect, main


def _set_temp_home(monkeypatch, home) -> None:
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))


@pytest.mark.parametrize(
    ("contents", "expected"),
    [
        ("engrim project guidance", True),
        ("unrelated project notes", False),
        (None, False),
    ],
)
@pytest.mark.filterwarnings("error::ResourceWarning")
def test_doctor_claude_md_no_resource_warning(
    tmp_path, monkeypatch, capsys, contents, expected
):
    home = tmp_path / "home"
    claude_dir = home / ".claude"
    claude_dir.mkdir(parents=True)
    claude_md = claude_dir / "CLAUDE.md"
    if contents is not None:
        claude_md.write_text(contents, encoding="utf-8")

    _set_temp_home(monkeypatch, home)

    db_path = tmp_path / "memory.db"
    conn = connect(str(db_path))
    try:
        args = build_parser().parse_args(["--db", str(db_path), "doctor", "--json"])
        cmd_doctor(conn, args)
    finally:
        conn.close()
    gc.collect()

    report = json.loads(capsys.readouterr().out)
    assert report["environments"]["claude_code"]["claude_md"] is expected


@pytest.mark.filterwarnings("error::ResourceWarning")
def test_doctor_claude_md_unreadable_returns_false(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    claude_md = home / ".claude" / "CLAUDE.md"
    # A directory at ~/.claude/CLAUDE.md exists on disk but fails open() with OSError
    # on every platform, even when tests run as root.
    claude_md.mkdir(parents=True)

    _set_temp_home(monkeypatch, home)

    db_path = tmp_path / "memory.db"
    conn = connect(str(db_path))
    try:
        args = build_parser().parse_args(["--db", str(db_path), "doctor", "--json"])
        cmd_doctor(conn, args)
    finally:
        conn.close()
    gc.collect()

    report = json.loads(capsys.readouterr().out)
    assert report["environments"]["claude_code"]["claude_md"] is False


def test_agy_hook_path_emits_no_resource_warnings(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / "memory.db")
    conn = connect(db)
    try:
        add_memory(
            conn,
            project="/test/proj",
            type="fact",
            summary="Host is Linux x86_64",
            origin_agent="antigravity",
        )
    finally:
        conn.close()

    boot_payload = {"workspacePaths": ["/test/proj"], "cwd": "/test/proj"}
    stop_payload = {"workspacePaths": ["/test/proj"]}

    with warnings.catch_warnings(record=True) as observed:
        warnings.simplefilter("always", ResourceWarning)

        handle_boot(boot_payload, db_path=db, print_output=False)
        gc.collect()

        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(boot_payload)))
        main(["--db", db, "hook", "--agent", "agy", "--event", "boot"])
        capsys.readouterr()
        gc.collect()

        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(stop_payload)))
        main(["--db", db, "hook", "--agent", "agy", "--event", "stop"])
        capsys.readouterr()
        gc.collect()

    resource_warnings = [
        warning for warning in observed
        if issubclass(warning.category, ResourceWarning)
    ]
    assert resource_warnings == []


def test_agy_boot_reaps_running_checkpoint_without_resource_warning(
    tmp_path, monkeypatch
):
    db = str(tmp_path / "memory.db")
    conn = connect(db)
    try:
        add_memory(
            conn,
            project="/test/proj",
            type="fact",
            summary="Host is Linux x86_64",
            origin_agent="antigravity",
        )
    finally:
        conn.close()

    real_popen = subprocess.Popen
    proc_refs: list[weakref.ReferenceType[subprocess.Popen]] = []

    def fake_checkpoint_popen(cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "checkpoint":
            cmd = [sys.executable, "-c", "import time; time.sleep(0.15)"]
        proc = real_popen(cmd, *args, **kwargs)
        proc_refs.append(weakref.ref(proc))
        return proc

    monkeypatch.setattr(agy_adapter.subprocess, "Popen", fake_checkpoint_popen)

    boot_payload = {"workspacePaths": ["/test/proj"], "cwd": "/test/proj"}
    with warnings.catch_warnings(record=True) as observed:
        warnings.simplefilter("always", ResourceWarning)

        handle_boot(boot_payload, db_path=db, print_output=False)
        gc.collect()

        deadline = time.monotonic() + 2.0
        while proc_refs and proc_refs[0]() is not None and time.monotonic() < deadline:
            time.sleep(0.05)
            gc.collect()

    assert len(proc_refs) == 1
    resource_warnings = [
        warning for warning in observed
        if issubclass(warning.category, ResourceWarning)
    ]
    assert resource_warnings == []
