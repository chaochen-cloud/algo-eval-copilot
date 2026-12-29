from __future__ import annotations

import json

import sqlalchemy as sa


def _make_legacy_db(path):
    engine = sa.create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(sa.text(
            "CREATE TABLE datasets (id VARCHAR(40) PRIMARY KEY, project_id VARCHAR(40), asset_id VARCHAR(40), "
            "name VARCHAR(200), description TEXT, filename VARCHAR(260), format VARCHAR(16), row_count INTEGER, "
            "sample_id_field VARCHAR(80), label_field VARCHAR(80), reference_policy VARCHAR(16), metadata_fields JSON, "
            "fields JSON, metadata_available JSON, checksum VARCHAR(64), artifact_path VARCHAR(500), created_at DATETIME)"
        ))
        conn.execute(sa.text(
            "CREATE TABLE data_assets (id VARCHAR(40) PRIMARY KEY, name VARCHAR(200), source_type VARCHAR(16), "
            "source_config JSON, field_mapping JSON, status VARCHAR(24), error TEXT, updated_at DATETIME)"
        ))
        conn.execute(sa.text(
            "INSERT INTO datasets (id, project_id, asset_id, name, checksum, created_at) VALUES "
            "('ds_1', 'prj_1', 'ast_1', '引用集', 'sum1', '2026-01-02 00:00:00'), "
            "('ds_2', 'prj_1', NULL, '直传集', 'sum2', '2026-01-02 00:00:00'), "
            "('ds_3', 'prj_1', 'ast_gone', '孤儿引用', 'sum3', '2026-01-02 00:00:00')"
        ))
        conn.execute(sa.text(
            "INSERT INTO data_assets (id, name, source_type, source_config, field_mapping, status, error, updated_at) VALUES "
            "('ast_1', '资产', 'http', '{\"url\": \"http://x\"}', '{\"sample_id_field\": \"id\"}', 'ready', NULL, '2026-01-01 00:00:00')"
        ))
    return engine


def test_init_db_merges_legacy_assets_and_is_idempotent(tmp_path, monkeypatch):
    from app import db as db_module

    engine = _make_legacy_db(tmp_path / "legacy.db")
    monkeypatch.setattr(db_module, "engine", engine)
    try:
        db_module.init_db()
        with engine.begin() as conn:
            rows = {r["id"]: r for r in conn.execute(sa.text(
                "SELECT id, source_type, source_config, field_mapping, status, error, checksum, updated_at FROM datasets"
            )).mappings().all()}
            assert rows["ds_1"]["source_type"] == "http" and rows["ds_1"]["status"] == "ready"
            assert json.loads(rows["ds_1"]["source_config"]) == {"url": "http://x"}
            assert json.loads(rows["ds_1"]["field_mapping"]) == {"sample_id_field": "id"}
            assert rows["ds_1"]["checksum"] == "sum1" and rows["ds_1"]["updated_at"] is not None
            assert rows["ds_2"]["source_type"] == "upload" and rows["ds_2"]["status"] == "ready"
            assert json.loads(rows["ds_2"]["source_config"]) == {} and rows["ds_2"]["error"] is None
            assert rows["ds_3"]["source_type"] == "upload" and rows["ds_3"]["status"] == "ready"
            assert conn.execute(sa.text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='data_assets'"
            )).first() is None
        db_module.init_db()
        with engine.begin() as conn:
            again = conn.execute(sa.text("SELECT source_type, status FROM datasets WHERE id='ds_1'")).mappings().one()
            assert again["source_type"] == "http" and again["status"] == "ready"
    finally:
        engine.dispose()


def test_init_db_fresh_db_skips_asset_migration(tmp_path, monkeypatch):
    from app import db as db_module

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    monkeypatch.setattr(db_module, "engine", engine)
    try:
        db_module.init_db()
        with engine.begin() as conn:
            columns = {c["name"] for c in sa.inspect(conn).get_columns("datasets")}
            assert {"source_type", "source_config", "field_mapping", "status", "error", "updated_at"} <= columns
            assert conn.execute(sa.text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='data_assets'"
            )).first() is None
    finally:
        engine.dispose()