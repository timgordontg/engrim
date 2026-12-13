"""A record must not count as 'holding' a turn that keeps its words but reverses the decision."""
from contextlib import closing

import engrim.cli as cli


def test_reversal_without_contrast_phrase_not_held(tmp_path):
    with closing(cli.connect(str(tmp_path / "m.db"))) as conn:
        cli.add_memory(conn, project="/p", type="decision", summary="Use Postgres for the queue")
        assert not cli._is_captured(
            conn, "/p", "We decided to use Kafka for the queue and keep Postgres for reporting.", None)
