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
            if not any(col["name"] == "workflow" for col in inspect(conn).get_columns("projects")):
                conn.execute(text("ALTER TABLE projects ADD COLUMN workflow JSON NOT NULL DEFAULT '{}'"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
