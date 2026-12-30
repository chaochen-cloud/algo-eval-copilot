from __future__ import annotations

from sqlalchemy import create_engine, text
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

    if engine.dialect.name == "sqlite":
        # 一次性清理旧评测域（数据集/结果集/标注作业/运行/报告/旧演示）的遗留表；幂等。
        with engine.begin() as conn:
            for table in ("demo_projects", "reports", "eval_runs", "annotation_jobs", "result_sets", "datasets", "data_assets"):
                conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "sqlite":
        from sqlalchemy import inspect

        with engine.begin() as conn:
            if not any(col["name"] == "warnings" for col in inspect(conn).get_columns("executions")):
                conn.execute(text("ALTER TABLE executions ADD COLUMN warnings INTEGER NOT NULL DEFAULT 0"))
            if not any(col["name"] == "kind" for col in inspect(conn).get_columns("sessions")):
                conn.execute(text("ALTER TABLE sessions ADD COLUMN kind VARCHAR(16) NOT NULL DEFAULT 'chat'"))
                conn.execute(text("UPDATE sessions SET kind='execution' WHERE title LIKE '评测执行%'"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
