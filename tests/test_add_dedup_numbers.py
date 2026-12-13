"""Duplicate guard must not swallow a summary that differs only by a date/number (a different fact)."""
import sqlite3
from contextlib import closing

from engrim.cli import main

TAIL = ": DJ entered Dog Mode after iPhone Wi-Fi presence timed out for ten minutes at the house"


def _add(db, summary):
    main(["--db", str(db), "add", "-p", "/p", "-t", "state", "-s", summary])


def test_different_date_long_summary_is_not_a_duplicate(tmp_path, capsys):
    db = tmp_path / "m.db"
    _add(db, "2026-12-13" + TAIL)
    _add(db, "2026-12-14" + TAIL)
    assert "duplicate of" not in capsys.readouterr().out
    with closing(sqlite3.connect(db)) as c:
        assert c.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 2
