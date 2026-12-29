from __future__ import annotations

import sqlalchemy as sa

NEW_TABLES = {"eval_tables", "eval_specs", "executions", "eval_reports"}
LEGACY_TABLES = {"demo_projects", "reports", "eval_runs", "annotation_jobs", "result_sets", "datasets", "data_assets"}


def _tables(engine) -> set[str]:
    with engine.begin() as conn:
        return set(sa.inspect(conn).get_table_names())


def test_init_db_fresh_db_creates_new_domain_tables(tmp_path, monkeypatch):
    from app import db as db_module

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    monkeypatch.setattr(db_module, "engine", engine)
    try:
        db_module.init_db()
        tables = _tables(engine)
        assert NEW_TABLES <= tables
        assert {"projects", "agent_profiles", "sessions", "session_events", "permission_requests"} <= tables
        assert not (LEGACY_TABLES & tables)
    finally:
        engine.dispose()


def test_init_db_drops_legacy_tables_and_is_idempotent(tmp_path, monkeypatch):
    from app import db as db_module

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as conn:
        for name in LEGACY_TABLES:
            conn.execute(sa.text(f"CREATE TABLE {name} (id VARCHAR(40) PRIMARY KEY, status VARCHAR(24))"))
        conn.execute(sa.text("INSERT INTO datasets (id, status) VALUES ('ds_old', 'ready')"))
    monkeypatch.setattr(db_module, "engine", engine)
    try:
        db_module.init_db()
        tables = _tables(engine)
        assert not (LEGACY_TABLES & tables)
        assert NEW_TABLES <= tables
        # 再次执行不报错，也不重建旧表
        db_module.init_db()
        tables = _tables(engine)
        assert not (LEGACY_TABLES & tables)
        assert NEW_TABLES <= tables
    finally:
        engine.dispose()