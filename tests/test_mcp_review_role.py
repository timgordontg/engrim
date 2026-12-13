"""MCP engrim_review passes the log row's role, so it filters pasted documents exactly like the CLI."""
import json
from contextlib import closing

import engrim.cli as cli
from engrim.mcp_server import _tool_review

DOC = "\n".join([
    "Here is the plan:",
    "- We decided to use Postgres for the queue instead of Redis.",
    "- Tests pass", "- Docs updated", "- Lint clean", "- Branch merged locally",
])


def _log(conn, ts, role):
    conn.execute("INSERT INTO log(ts, project, session, role, content) VALUES(?,?,?,?,?)",
                 (ts, "/p", "s1", role, DOC))
    conn.commit()


def _uncaptured(conn):
    return json.loads(_tool_review(conn, {"project": "/p"}))["uncaptured"]


def test_mcp_review_skips_user_pasted_doc_but_keeps_agent_wrapup(tmp_path):
    with closing(cli.connect(str(tmp_path / "u.db"))) as conn:
        _log(conn, "2026-12-12T11:18:00", "user")       # pasted document -> not a decision
        assert _uncaptured(conn) == []
    with closing(cli.connect(str(tmp_path / "a.db"))) as conn:
        _log(conn, "2026-12-12T11:18:00", "assistant")  # agent wrap-up -> still reviewable
        found = _uncaptured(conn)
        assert len(found) == 1 and "decided to use Postgres" in found[0]["summary"]
