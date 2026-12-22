"""`engrim review` must not flag pasted instruction/template lines, nor decisions memory already holds."""
from contextlib import closing

import pytest

import engrim.cli as cli


LINE_A = ('- Anything that needs a person physically (mail, sign, pay, call, log in): '
          'todo add <key> "<concrete step>" --by owner')
LINE_B = ('- Remote work: the build agent delivers it (files via upload; tasks via the queue) '
          'instead of telling me what to paste.')

PASTED = "\n".join([
    "You are the planner. Each run, follow these rules",
    "## Routing",
    "- Decide what matters today and keep each decision small",
    LINE_A,
    LINE_B,
    "- Anything else goes to the queue",
    "## Output",
    "- One line per item",
    "- No preamble",
])

GENUINE = "we decided to use Postgres for the queue"


@pytest.fixture
def store(tmp_path):
    db = str(tmp_path / "memory.db")
    with closing(cli.connect(db)) as conn:
        yield conn, db


def _log(conn, ts, content, role="user"):
    conn.execute("INSERT INTO log(ts, project, session, role, content) VALUES(?,?,?,?,?)",
                 (ts, "/p", "s1", role, content))
    conn.commit()


def _review(db, capsys):
    cli.main(["--db", db, "review", "-p", "/p"])
    return capsys.readouterr().out


def test_pasted_template_lines_are_not_flagged(store, capsys):
    conn, db = store
    _log(conn, "2026-12-12T11:16:00", PASTED)
    _log(conn, "2026-12-12T11:17:00", "Rules:\n" + PASTED.replace(LINE_A + "\n", ""))
    out = _review(db, capsys)
    assert "Anything that needs a person" not in out
    assert "Remote work" not in out
    assert "may not be" not in out


def test_placeholder_line_is_template_even_alone():
    assert cli._decision_snippet("Decision rule: todo add <key> \"<concrete step>\"") == ""


def test_prose_typed_before_a_paste_survives():
    text = "We decided to use Postgres for the queue.\n" + PASTED
    assert cli._decision_snippet(text) == "We decided to use Postgres for the queue."


def test_genuine_short_decision_is_still_flagged(store, capsys):
    conn, db = store
    _log(conn, "2026-12-12T11:16:00", PASTED)
    _log(conn, "2026-12-12T11:18:00", GENUINE)
    out = _review(db, capsys)
    assert "1 may not be" in out
    assert GENUINE in out
    assert "Remote work" not in out


WORDY = ("OK so after a lot of back and forth benchmarking options with everyone, "
         "we decided to use Postgres for the queue.")


def test_decision_held_by_active_record_is_not_flagged(store, capsys):
    conn, db = store
    cli.add_memory(conn, project="/p", type="decision", summary="Use Postgres for the queue")
    _log(conn, "2026-12-12T11:18:00", WORDY)
    assert cli._is_captured(conn, "/p", WORDY, None)
    out = _review(db, capsys)
    assert "1 look captured, 0 may not be" in out


def test_superseded_record_does_not_count_as_captured(store, capsys):
    conn, db = store
    cli.add_memory(conn, project="/p", type="decision", summary="Use Postgres for the queue")
    conn.execute("UPDATE memories SET status='superseded' WHERE project='/p'")
    conn.commit()
    _log(conn, "2026-12-12T11:18:00", WORDY)
    assert not cli._is_captured(conn, "/p", WORDY, None)
    out = _review(db, capsys)
    assert "1 may not be" in out


def test_record_in_other_project_does_not_count(store):
    conn, _ = store
    cli.add_memory(conn, project="/other", type="decision", summary="Use Postgres for the queue")
    assert not cli._is_captured(conn, "/p", WORDY, None)


def test_negated_decision_is_not_held_by_affirmative_record(store):
    conn, _ = store
    cli.add_memory(conn, project="/p", type="decision", summary="Use Postgres for the queue")
    assert not cli._is_captured(conn, "/p", "We decided not to use Postgres for the queue.", None)


def test_assistant_bulleted_wrapup_decision_still_flagged(store, capsys):
    conn, db = store
    _log(conn, "2026-12-12T11:18:00", "\n".join([
        "Summary of where we landed:",
        "- We decided to use Postgres for the queue instead of Redis.",
        "- Tests pass", "- Docs updated", "- Lint clean", "- Branch merged locally",
    ]), role="assistant")
    assert "1 may not be" in _review(db, capsys)


def test_generic_type_is_not_a_placeholder():
    text = "We decided to return Optional<String> instead of null."
    assert cli._decision_snippet(text) == text


def test_reversed_decision_not_held_by_old_record(store):
    conn, _ = store
    cli.add_memory(conn, project="/p", type="decision", summary="Use Redis for the queue")
    assert not cli._is_captured(conn, "/p", "We decided to use Postgres for the queue instead of Redis.", None)
