"""The auto-curate nudge must be clearable: engrim's own echoed output is not a decision, and an
all-noise backlog can be dismissed without writing a junk record. Plus the post-compaction boot."""
import io
import json
import re
import sqlite3

import engrim.cli as cli
from engrim.cli import main


def _insert_log(db, project, content, role="assistant", ts="2026-06-20T09:00:00"):
    con = sqlite3.connect(db)
    con.execute("INSERT INTO log(ts,project,session,role,content,raw,msg_uuid) VALUES(?,?,?,?,?,?,?)",
                (ts, project, "s1", role, content, "{}", None))
    con.commit()
    con.close()


def _seeded(tmp_path):
    db = tmp_path / "m.db"
    main(["--db", str(db), "add", "-p", "/p", "-t", "fact", "-s", "seed record"])
    return str(db)


# A real `engrim review` result as a host logged it (tool output wrapper, CRLF line ends).
_REVIEW_ECHO = (
    "The command exited with code 0.\nOutput:\n"
    "review · project=/p\r\n"
    "  log: 10 turns (scanned last 10) · curated: 1 active records\r\n"
    "  3 decision-signal turn(s) detected; 0 look captured, 3 may not be.\r\n\r\n"
    "⚠ these recent decisions don't clearly appear in curated memory: capture before you clear?\r\n\r\n"
    "  · [2026-06-19T10:00] We decided to go with Redis instead of Memcached.\r\n"
    "  · [2026-06-19T09:00] If reporting what model you are, please use a human readable name instead.\r\n"
    "\r\n  capture with:  engrim add -t decision -s \"…\"   (your agent can do this for you)\r\n"
)


def test_strip_keeps_real_text_and_drops_echo():
    out = cli._strip_engrim_echo("We decided to use Postgres.\n" + _REVIEW_ECHO)
    assert "We decided to use Postgres." in out
    assert "Redis" not in out and "review · project" not in out


def test_echoed_review_output_is_not_a_decision(tmp_path, capsys):
    db = _seeded(tmp_path)
    _insert_log(db, "/p", _REVIEW_ECHO, ts="2026-06-21T10:00:00")
    conn = cli.connect(db)
    assert cli._uncaptured_count(conn, "/p") == 0
    capsys.readouterr()
    main(["--db", db, "review", "-p", "/p"])
    assert "Redis" not in capsys.readouterr().out


def test_echoed_boot_pack_and_minder_lines_are_not_decisions(tmp_path):
    db = _seeded(tmp_path)
    _insert_log(db, "/p",
                "- #12 [DECISION] (via CLI): we decided to switch to uv\n"
                "- [decision] README metaphor: going with the save button\n"
                "- [2026-06-19T10:00] We settled on SQLite.\n"
                '      "summary": "We decided to go with Redis instead of Memcached.",\n'
                "[engrim · auto-curate] 9 decisions are logged; skip reversed calls instead of adding.",
                role="user", ts="2026-06-21T10:00:00")
    assert cli._uncaptured_count(cli.connect(db), "/p") == 0


def test_real_decision_in_same_turn_as_echo_still_counts(tmp_path):
    db = _seeded(tmp_path)
    _insert_log(db, "/p", _REVIEW_ECHO + "\nSeparately, we decided to move the queue onto SQS.",
                ts="2026-06-21T10:00:00")
    assert cli._uncaptured_count(cli.connect(db), "/p") == 1


def test_dismiss_clears_the_backlog_without_a_record(tmp_path, capsys):
    db = _seeded(tmp_path)
    _insert_log(db, "/p", "We decided to water the office plants weekly.", ts="2026-06-21T10:00:00")
    conn = cli.connect(db)
    assert cli._uncaptured_count(conn, "/p") == 1
    n_records = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]

    main(["--db", db, "review", "-p", "/p", "--dismiss"])
    assert "dismissed" in capsys.readouterr().out
    conn = cli.connect(db)
    assert cli._uncaptured_count(conn, "/p") == 0                      # memo invalidated too
    assert conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == n_records
    main(["--db", db, "review", "-p", "/p"])
    out = capsys.readouterr().out
    assert "plants" not in out


def test_decision_after_dismiss_is_still_flagged(tmp_path, capsys):
    db = _seeded(tmp_path)
    _insert_log(db, "/p", "We decided to water the office plants weekly.", ts="2026-06-21T10:00:00")
    main(["--db", db, "review", "-p", "/p", "--dismiss"])
    _insert_log(db, "/p", "We decided to migrate billing to Kafka.", ts="2026-06-21T11:00:00")
    assert cli._uncaptured_count(cli.connect(db), "/p") == 1
    capsys.readouterr()
    main(["--db", db, "review", "-p", "/p"])
    out = capsys.readouterr().out
    assert "Kafka" in out and "plants" not in out
    assert int(re.search(r"(\d+) may not be", out).group(1)) == 1


def test_dismiss_with_empty_log_is_graceful(tmp_path, capsys):
    db = _seeded(tmp_path)
    capsys.readouterr()
    main(["--db", db, "review", "-p", "/p", "--dismiss"])
    assert "nothing to dismiss" in capsys.readouterr().out


def _boot(db, monkeypatch, capsys, payload):
    monkeypatch.setattr(cli, "_claude_transcripts", lambda: [])
    stdin = io.StringIO(json.dumps(payload))
    stdin.isatty = lambda: False
    monkeypatch.setattr("sys.stdin", stdin)
    capsys.readouterr()
    main(["--db", db, "hook", "-p", "/p"])
    return json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]


def test_boot_after_compaction_says_so(tmp_path, monkeypatch, capsys):
    db = _seeded(tmp_path)
    cli.connect(db).execute("INSERT INTO engrim_meta(project,key,value) VALUES('/p',?,?)",
                            (cli.SEED_KEY, "x")).connection.commit()
    _insert_log(db, "/p", "We decided to migrate billing to Kafka.", ts="2099-01-01T10:00:00")
    _insert_log(db, "/p", "We chose to water the office plants weekly.", ts="2099-01-01T10:05:00")
    ctx = _boot(db, monkeypatch, capsys, {"source": "compact"})
    assert "just compacted" in ctx and "prior session" not in ctx
    ctx = _boot(db, monkeypatch, capsys, {"source": "startup"})
    assert "prior session" in ctx and "just compacted" not in ctx
