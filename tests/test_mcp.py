"""MCP stdio server - drives engrim.mcp_server.serve() with a JSON-RPC script and
asserts the responses, with no MCP client or network needed."""
import io
import json
import sqlite3
from contextlib import closing

import pytest

from engrim.cli import add_memory, connect
from engrim.mcp_server import serve, TOOLS


def _run(conn, requests):
    """Feed JSON-RPC messages through serve() and return the parsed response frames."""
    inp = io.StringIO("".join(json.dumps(r) + "\n" for r in requests))
    out = io.StringIO()
    serve(conn, inp=inp, out=out)
    return [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]


def test_initialize_and_tools_list(tmp_path):
    conn = connect(str(tmp_path / "m.db"))
    resp = _run(conn, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},  # no response expected
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ])
    assert len(resp) == 2                                    # the notification produced no frame
    init = resp[0]["result"]
    assert init["serverInfo"]["name"] == "engrim"
    assert init["protocolVersion"] == "2025-06-18"           # client version echoed
    names = {t["name"] for t in resp[1]["result"]["tools"]}
    assert names == {"engrim_recall", "engrim_context", "engrim_add", "engrim_review"}
    assert {t["name"] for t in TOOLS} == names


def test_tools_list_output_schemas():
    # Every tool must advertise an outputSchema so clients can validate
    # structured results without guessing shapes.
    for tool in TOOLS:
        schema = tool.get("outputSchema")
        assert isinstance(schema, dict), f"Tool {tool['name']} is missing outputSchema"
        assert schema.get("type") in ("object", "array", "string"), \
            f"Tool {tool['name']} has unexpected outputSchema type"
        assert isinstance(schema.get("description"), str), \
            f"Tool {tool['name']} outputSchema is missing a description"


def test_add_then_recall_and_context(tmp_path):
    db = str(tmp_path / "m.db")
    conn = connect(db)
    resp = _run(conn, [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "engrim_add",
            "arguments": {"type": "decision", "summary": "retrieval beats stuffing the context window",
                          "project": "/proj", "tags": ["memory", "design"]}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "engrim_add",
            "arguments": {"type": "fact", "summary": "unrelated note about coffee", "project": "/proj"}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "engrim_recall",
            "arguments": {"query": "retrieval context", "project": "/proj"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "engrim_context", "arguments": {"project": "/proj"}}},
    ])

    add_res = json.loads(resp[0]["result"]["content"][0]["text"])
    assert add_res["id"] == 1 and add_res["type"] == "decision"
    # the record really landed in the store
    c = sqlite3.connect(db)
    assert c.execute("SELECT summary FROM memories WHERE id=1").fetchone()[0] == \
        "retrieval beats stuffing the context window"
    assert json.loads(c.execute("SELECT tags FROM memories WHERE id=1").fetchone()[0]) == ["memory", "design"]

    recall_res = json.loads(resp[2]["result"]["content"][0]["text"])
    summaries = [r["summary"] for r in recall_res["records"]]
    assert "retrieval beats stuffing the context window" in summaries

    ctx_res = json.loads(resp[3]["result"]["content"][0]["text"])
    assert ctx_res["loaded"] >= 1
    assert any("retrieval beats" in r["summary"] for r in ctx_res["records"])


def test_codex_mcp_client_attributes_writes_to_codex(tmp_path):
    db = str(tmp_path / "m.db")
    conn = connect(db)

    response = _run(conn, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18",
            "clientInfo": {"name": "codex-cli", "version": "0.155.1"},
        }},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "engrim_add",
            "arguments": {"type": "fact", "summary": "written by Codex", "project": "/proj"},
        }},
    ])

    added = response[1]["result"]["structuredContent"]
    assert added["origin_agent"] == "codex"
    stored = sqlite3.connect(db).execute(
        "SELECT origin_agent FROM memories WHERE summary = ?", ("written by Codex",)
    ).fetchone()
    assert stored == ("codex",)


def test_tool_results_include_structured_content_matching_text(tmp_path):
    # Tools advertise outputSchema, so strict clients (OpenCode) require
    # structuredContent alongside the text content.
    conn = connect(str(tmp_path / "m.db"))
    resp = _run(conn, [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "engrim_add",
            "arguments": {"type": "fact", "summary": "structured results", "project": "/proj"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "engrim_recall",
            "arguments": {"query": "structured", "project": "/proj"}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "engrim_context", "arguments": {"project": "/proj"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "engrim_review", "arguments": {"project": "/proj"}}},
    ])
    for frame in resp:
        result = frame["result"]
        assert result["isError"] is False
        assert result["structuredContent"] == json.loads(result["content"][0]["text"])


def test_unknown_tool_and_bad_args_are_in_band_errors(tmp_path):
    conn = connect(str(tmp_path / "m.db"))
    resp = _run(conn, [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "engrim_nope", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "engrim_add", "arguments": {"type": "bogus", "summary": "x", "project": "/p"}}},
    ])
    assert resp[0]["error"]["code"] == -32602                # unknown tool -> JSON-RPC error
    assert resp[1]["result"]["isError"] is True              # bad tool args -> in-band tool error
    assert "type must be one of" in resp[1]["result"]["content"][0]["text"]
    assert "structuredContent" not in resp[1]["result"]      # in-band errors carry no structured payload


def _review(conn, project="/p"):
    response = _run(conn, [{
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "engrim_review", "arguments": {"project": project}},
    }])[0]
    assert "error" not in response
    assert not response["result"].get("isError", False)
    return json.loads(response["result"]["content"][0]["text"])


def _log_turn(conn, project, content):
    conn.execute(
        "INSERT INTO log(ts, project, session, role, content) VALUES(?,?,?,?,?)",
        ("2026-09-07T12:00:00", project, "review-test", "user", content),
    )
    conn.commit()


@pytest.mark.parametrize("has_memory", [False, True])
@pytest.mark.parametrize("other_project_logged", [False, True])
def test_review_without_project_transcript_is_unknown(tmp_path, has_memory, other_project_logged):
    with closing(connect(str(tmp_path / "m.db"))) as conn:
        if has_memory:
            add_memory(conn, project="/p", type="decision",
                       summary="We decided to use Redis for session storage.")
        if other_project_logged:
            _log_turn(conn, "/other", "We decided to use Redis for session storage.")

        result = _review(conn)

    assert result["safe_to_clear"] is None
    assert result["total_log_turns"] == 0
    assert result["scanned_turns"] == 0
    assert result["active_curated"] == int(has_memory)
    assert result["uncaptured_count"] == 0
    assert result["uncaptured"] == []
    assert "insufficient evidence" in result["message"].lower()


@pytest.mark.parametrize("captured", [False, True])
def test_review_with_logged_decision_has_a_boolean_verdict(tmp_path, captured):
    decision = "We decided to use Redis for session storage."
    with closing(connect(str(tmp_path / "m.db"))) as conn:
        _log_turn(conn, "/p", decision)
        if captured:
            add_memory(conn, project="/p", type="decision", summary=decision)

        result = _review(conn)

    assert result["safe_to_clear"] is captured
    assert result["total_log_turns"] == result["scanned_turns"] == 1
    assert result["uncaptured_count"] == int(not captured)
    assert [item["summary"] for item in result["uncaptured"]] == ([] if captured else [decision])


def test_review_reassesses_after_logging_starts(tmp_path):
    decision = "We decided to use Redis for session storage."
    with closing(connect(str(tmp_path / "m.db"))) as conn:
        assert _review(conn)["safe_to_clear"] is None

        # Saving a memory does not establish what happened in the unlogged session.
        add_memory(conn, project="/p", type="decision", summary=decision)
        assert _review(conn)["safe_to_clear"] is None

        _log_turn(conn, "/p", decision)
        assert _review(conn)["safe_to_clear"] is True

        _log_turn(conn, "/p", "We chose Postgres for billing.")
        result = _review(conn)
        assert result["safe_to_clear"] is False
        assert result["uncaptured_count"] == 1


def test_bare_engrim_invoked_over_stdio_runs_mcp_server(tmp_path, monkeypatch, capsys):
    from engrim.cli import main
    db_path = str(tmp_path / "m.db")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    main(["--db", db_path])
    out = capsys.readouterr().out
    resp = json.loads(out.strip())
    assert resp["id"] == 1
    assert resp["result"]["serverInfo"]["name"] == "engrim"


def test_context_declares_result_size_hint():
    # Claude Code persists oversized tool results to disk and shows the model a preview; the boot
    # pack must not silently vanish that way. Only engrim_context needs the raised threshold.
    ctx = next(t for t in TOOLS if t["name"] == "engrim_context")
    size = ctx["_meta"]["anthropic/maxResultSizeChars"]
    assert isinstance(size, int) and 0 < size <= 500_000


@pytest.mark.parametrize(("client", "expected"), [("audit", "mcp"), ("Windsurf", "windsurf")])
def test_unknown_mcp_client_is_not_labelled_cursor(tmp_path, client, expected):
    db = str(tmp_path / "m.db")
    conn = connect(db)
    _run(conn, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "clientInfo": {"name": client, "version": "1"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "engrim_add",
            "arguments": {"type": "fact", "summary": "written by some client", "project": "/proj"}}},
    ])
    stored = sqlite3.connect(db).execute(
        "SELECT origin_agent FROM memories WHERE summary = ?", ("written by some client",)).fetchone()
    assert stored == (expected,)
