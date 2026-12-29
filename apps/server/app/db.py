from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config


class Base(DeclarativeBase):
    pass


engine = create_engine(
    config.DATABASE_URL,
    connect_args={"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def init_db() -> None:
    from . import models  # noqa: F401  (register mappings)

    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            conn.execute(text("BEGIN IMMEDIATE"))
            if not any(col["name"] == "reference_policy" for col in inspect(conn).get_columns("datasets")):
                conn.execute(text("ALTER TABLE datasets ADD COLUMN reference_policy VARCHAR(16) NOT NULL DEFAULT 'required'"))
            if not any(col["name"] == "combination_defaults" for col in inspect(conn).get_columns("projects")):
                conn.execute(text("ALTER TABLE projects ADD COLUMN combination_defaults JSON NOT NULL DEFAULT '[]'"))
            if not any(col["name"] == "asset_id" for col in inspect(conn).get_columns("datasets")):
                conn.execute(text("ALTER TABLE datasets ADD COLUMN asset_id VARCHAR(40)"))
            result_columns = inspect(conn).get_columns("result_sets")
            if not any(col["name"] == "annotation_job_id" for col in result_columns):
                conn.execute(text("ALTER TABLE result_sets ADD COLUMN annotation_job_id VARCHAR(40)"))
            if not any(col["name"] == "annotation_revision" for col in result_columns):
                conn.execute(text("ALTER TABLE result_sets ADD COLUMN annotation_revision INTEGER"))
            if not any(col["name"] == "mode" for col in inspect(conn).get_columns("annotation_jobs")):
                conn.execute(text("ALTER TABLE annotation_jobs ADD COLUMN mode VARCHAR(16) NOT NULL DEFAULT 'judge'"))
            if not any(col["name"] == "archived_at" for col in inspect(conn).get_columns("annotation_jobs")):
                conn.execute(text("ALTER TABLE annotation_jobs ADD COLUMN archived_at DATETIME"))
            # 进程重启会中断正在执行的作业任务，遗留的 running 状态需恢复：
            # 已有完成修订的回到 ready（最新派生集仍可用），从未完成的标记 failed 提示重跑。
            conn.execute(text("UPDATE annotation_jobs SET status='ready' WHERE status='running' AND revision > 0"))
            conn.execute(text("UPDATE annotation_jobs SET status='failed', error='服务重启中断了上次运行，请重跑' WHERE status='running' AND revision = 0"))
            if not any(col["name"] == "workflow" for col in inspect(conn).get_columns("projects")):
                conn.execute(text("ALTER TABLE projects ADD COLUMN workflow JSON NOT NULL DEFAULT '{}'"))
            dataset_columns = inspect(conn).get_columns("datasets")
            for name, ddl in (
                ("source_type", "ALTER TABLE datasets ADD COLUMN source_type VARCHAR(16) NOT NULL DEFAULT 'upload'"),
                ("source_config", "ALTER TABLE datasets ADD COLUMN source_config JSON NOT NULL DEFAULT '{}'"),
                ("field_mapping", "ALTER TABLE datasets ADD COLUMN field_mapping JSON NOT NULL DEFAULT '{}'"),
                ("status", "ALTER TABLE datasets ADD COLUMN status VARCHAR(24) NOT NULL DEFAULT 'ready'"),
                ("error", "ALTER TABLE datasets ADD COLUMN error TEXT"),
                ("updated_at", "ALTER TABLE datasets ADD COLUMN updated_at DATETIME"),
            ):
                if not any(col["name"] == name for col in dataset_columns):
                    conn.execute(text(ddl))
            if inspect(conn).has_table("data_assets"):
                # Merge the removed workspace asset layer into project datasets, then drop it.
                conn.execute(text(
                    "UPDATE datasets SET "
                    "source_type = COALESCE((SELECT a.source_type FROM data_assets a WHERE a.id = datasets.asset_id), 'upload'), "
                    "source_config = COALESCE((SELECT a.source_config FROM data_assets a WHERE a.id = datasets.asset_id), '{}'), "
                    "field_mapping = COALESCE((SELECT a.field_mapping FROM data_assets a WHERE a.id = datasets.asset_id), '{}'), "
                    "status = COALESCE((SELECT a.status FROM data_assets a WHERE a.id = datasets.asset_id), 'ready'), "
                    "error = (SELECT a.error FROM data_assets a WHERE a.id = datasets.asset_id), "
                    "updated_at = COALESCE((SELECT a.updated_at FROM data_assets a WHERE a.id = datasets.asset_id), created_at) "
                    "WHERE asset_id IS NOT NULL"
                ))
                conn.execute(text("DROP TABLE data_assets"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
