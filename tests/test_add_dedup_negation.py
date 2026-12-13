"""Duplicate guard must not swallow a negated (meaning-reversing) summary."""
import sqlite3
from contextlib import closing

from engrim.cli import main


def _add(db, summary):
    main(["--db", str(db), "add", "-p", "/p", "-t", "decision", "-s", summary])


def test_negated_summary_is_not_a_duplicate(tmp_path, capsys):
    db = tmp_path / "m.db"
    _add(db, "Use Postgres for the job queue in every production deployment region")
    _add(db, "Never use Postgres for the job queue in every production deployment region")
    assert "duplicate of" not in capsys.readouterr().out
    with closing(sqlite3.connect(db)) as c:
        assert c.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 2
