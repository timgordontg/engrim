"""Duplicate guard on `engrim add` (and the MCP engrim_add tool)."""
import json
import sqlite3
from contextlib import closing

import engrim.cli as cli
from engrim.cli import main
from engrim.mcp_server import _tool_add

BASE = "2026-12-11: DJ entered Dog Mode after iPhone Wi-Fi presence timed out"


def _add(db, summary, project="/p", *extra):
    main(["--db", str(db), "add", "-p", project, "-t", "state", "-s", summary, *extra])


def _count(db):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT COUNT(*) FROM memories").fetchone()[0]


def test_exact_duplicate_is_skipped(tmp_path, capsys):
    db = tmp_path / "m.db"
    _add(db, BASE)
    capsys.readouterr()
    _add(db, BASE)  # returns normally -> exit 0
    assert "duplicate of #1 (use --force to add anyway)" in capsys.readouterr().out
    assert _count(db) == 1


def test_punctuation_and_case_only_duplicate_is_skipped(tmp_path, capsys):
    db = tmp_path / "m.db"
    _add(db, BASE)
    capsys.readouterr()
    _add(db, "2026-12-11  DJ entered dog mode after iPhone Wi-Fi presence timed out.")
    assert "duplicate of #1" in capsys.readouterr().out
    assert _count(db) == 1


def test_near_duplicate_is_skipped(tmp_path, capsys):
    db = tmp_path / "m.db"
    _add(db, BASE)
    capsys.readouterr()
    _add(db, BASE + " again")  # 14 of 15 tokens shared -> Jaccard ~0.93
    assert "duplicate of #1" in capsys.readouterr().out
    assert _count(db) == 1


def test_distinct_summary_is_not_a_duplicate(tmp_path):
    db = tmp_path / "m.db"
    _add(db, "fact number 1 with some length")
    _add(db, "fact number 2 with some length")
    assert _count(db) == 2


def test_different_project_is_not_a_duplicate(tmp_path):
    db = tmp_path / "m.db"
    _add(db, BASE, "/a")
    _add(db, BASE, "/b")
    assert _count(db) == 2


def test_superseded_record_is_not_a_duplicate(tmp_path):
    db = tmp_path / "m.db"
    _add(db, BASE)
    main(["--db", str(db), "supersede", "--id", "1", "--status", "superseded"])
    _add(db, BASE)
    assert _count(db) == 2


def test_force_inserts_duplicate(tmp_path, capsys):
    db = tmp_path / "m.db"
    _add(db, BASE)
    _add(db, BASE, "/p", "--force")
    assert _count(db) == 2
    assert "duplicate of" not in capsys.readouterr().out


def test_mcp_add_reports_duplicate_of(tmp_path):
    with closing(cli.connect(str(tmp_path / "m.db"))) as conn:
        first = json.loads(_tool_add(conn, {"type": "state", "summary": BASE, "project": "/p"}))
        dup = json.loads(_tool_add(conn, {"type": "state", "summary": BASE.upper(), "project": "/p"}))
        assert dup["duplicate_of"] == first["id"] == dup["id"]
        forced = json.loads(_tool_add(conn, {"type": "state", "summary": BASE, "project": "/p",
                                             "force": True}))
        assert "duplicate_of" not in forced and forced["id"] != first["id"]
        assert conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 2
