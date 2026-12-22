"""Tests for the shared embedding backfill used by `setup` and `embed`."""
from contextlib import closing

from engrim import cli


def test_backfill_embeddings_skips_current_model_unless_forced(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_EMBEDDER_OVERRIDE", (None, None))  # keep add_memory lexical
    with closing(cli.connect(str(tmp_path / "m.db"))) as conn:
        a = cli.add_memory(conn, project="/p", type="fact", summary="alpha")
        cli.add_memory(conn, project="/p", type="fact", summary="beta")
        cli.add_memory(conn, project="/p", type="fact", summary="gone", status="superseded")
        cli.add_memory(conn, project="/other", type="fact", summary="elsewhere")

        fn = lambda t: [1.0, 0.0]
        assert cli._backfill_embeddings(conn, "/p", fn, "m1") == 2
        assert cli._backfill_embeddings(conn, "/p", fn, "m1") == 0
        assert cli._backfill_embeddings(conn, "/p", fn, "m1", force=True) == 2
        assert cli._backfill_embeddings(conn, "/p", fn, "m2") == 2

        models = {r[0]: r[1] for r in conn.execute("SELECT memory_id, model FROM embedding")}
        assert len(models) == 2 and models[a] == "m2"
