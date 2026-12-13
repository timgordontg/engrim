"""Duplicate guard must not treat reordered tokens (different dates / reversed meaning) as duplicates."""
import sqlite3
from contextlib import closing

from engrim.cli import main


def _add(db, summary, project="/p"):
    main(["--db", str(db), "add", "-p", project, "-t", "state", "-s", summary])


def _count(db):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT COUNT(*) FROM memories").fetchone()[0]


def test_different_date_same_digits_is_not_a_duplicate(tmp_path, capsys):
    db = tmp_path / "m.db"
    _add(db, "2026-12-11: DJ entered Dog Mode after iPhone Wi-Fi presence timed out")
    _add(db, "2026-11-12: DJ entered Dog Mode after iPhone Wi-Fi presence timed out")
    assert "duplicate of" not in capsys.readouterr().out
    assert _count(db) == 2


def test_reversed_meaning_is_not_a_duplicate(tmp_path, capsys):
    db = tmp_path / "m.db"
    _add(db, "prefer tabs over spaces")
    _add(db, "prefer spaces over tabs")
    assert "duplicate of" not in capsys.readouterr().out
    assert _count(db) == 2
