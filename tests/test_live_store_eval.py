"""Live-store evaluation of the #24 duplicate guard and the #25 review pasted-doc filter.

Opt-in: runs only with ENGRIM_LIVE_EVAL=1 and when the user's real store exists
(~/.engrim/memory.db). The store is opened READ-ONLY
(sqlite uri mode=ro) and copied with the sqlite backup API into tmp_path; every query runs against
the copy, so the live file is never written. Assertions are on structure, not live content, so the
suite stays green as the store changes. The raw findings land in tmp_path/report.json."""
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import engrim.cli as cli

LIVE = Path.home() / ".engrim" / "memory.db"
TOP_PROJECTS, LAST_ROWS = 5, 300

pytestmark = pytest.mark.skipif(
    os.environ.get("ENGRIM_LIVE_EVAL") != "1" or not LIVE.exists(),
    reason="live-store eval is opt-in: set ENGRIM_LIVE_EVAL=1 (needs ~/.engrim/memory.db)")


def _old_decision_snippet(text, cues=cli._DECISION_CUES):
    """The review detector's snippet function BEFORE #25 (no role, no pasted-doc filter)."""
    flat = (text or "").replace("\n", " ")
    for s in re.split(r"(?<=[.!?])\s+", flat):
        if any(cue in s.lower() for cue in cues):
            return s.strip()
    return flat.strip()


@pytest.fixture
def live_copy(tmp_path):
    copy = tmp_path / "live_copy.db"
    with closing(sqlite3.connect(f"file:{LIVE}?mode=ro", uri=True)) as src, \
            closing(sqlite3.connect(copy)) as dst:
        src.backup(dst)
    conn = sqlite3.connect(copy)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


class _Earlier:
    """Stand-in connection: find_duplicate sees only the given (earlier) rows, as `add` would have."""

    def __init__(self, rows):
        self.rows = rows

    def execute(self, _sql, _params):
        return iter(self.rows)


def _dedup_pairs(conn):
    pairs = []
    for (project,) in conn.execute("SELECT DISTINCT project FROM memories ORDER BY project").fetchall():
        rows = conn.execute("SELECT id, summary FROM memories WHERE project=? AND status='active' "
                            "ORDER BY id", (project,)).fetchall()
        for i, r in enumerate(rows):
            hit = cli.find_duplicate(_Earlier(rows[:i]), project, r["summary"])
            if hit is not None:
                pairs.append({"project": project, "a": hit, "b": r["id"],
                              "a_summary": next(x["summary"] for x in rows[:i] if x["id"] == hit),
                              "b_summary": r["summary"]})
    return pairs


def _review_drops(conn):
    projects = [r[0] for r in conn.execute(
        "SELECT project, COUNT(*) n FROM log GROUP BY project ORDER BY n DESC LIMIT ?", (TOP_PROJECTS,))]
    drops, stats = [], {}
    for project in projects:
        rows = conn.execute("SELECT ts, role, content FROM log WHERE project=? ORDER BY ts DESC LIMIT ?",
                            (project, LAST_ROWS)).fetchall()
        old_n = new_n = 0
        for r in rows:
            content = cli._strip_engrim_echo(r["content"])
            if not any(cue in (content or "").lower() for cue in cli._DECISION_CUES):
                continue
            old = _old_decision_snippet(content)
            if not old or cli._looks_like_narration(old):
                continue
            old_n += 1
            new = cli._decision_snippet(content, role=r["role"])
            if new and not cli._looks_like_narration(new):
                new_n += 1
            if " ".join(new.split()) == " ".join(old.split()) or new[:300] == old[:300]:   # same snippet kept
                continue
            drops.append({"project": project, "ts": r["ts"], "role": r["role"], "old": old[:300],
                          "new": new[:300], "content": (content or "")[:3000]})
        stats[project] = {"scanned": len(rows), "old_snippets": old_n, "new_snippets": new_n}
    return stats, drops


def test_live_store_eval(live_copy, tmp_path):
    conn = live_copy
    pairs = _dedup_pairs(conn)
    stats, drops = _review_drops(conn)
    report = {
        "active": conn.execute("SELECT COUNT(*) FROM memories WHERE status='active'").fetchone()[0],
        "projects": conn.execute("SELECT COUNT(DISTINCT project) FROM memories").fetchone()[0],
        "pairs": pairs, "review": stats, "drops": drops,
    }
    (tmp_path / "report.json").write_text(json.dumps(report, indent=1))

    for p in pairs:                       # a flagged pair is an earlier record in the same project
        assert p["a"] < p["b"]
    assert len(stats) <= TOP_PROJECTS
    for s in stats.values():
        assert s["scanned"] <= LAST_ROWS
        assert s["old_snippets"] <= s["scanned"] and s["new_snippets"] <= s["scanned"]
    for d in drops:
        assert d["old"] and d["new"] != d["old"]
