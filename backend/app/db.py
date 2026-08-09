from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def init_db() -> None:
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_material_columns()


def _ensure_material_columns() -> None:
    inspector = inspect(engine)
    if not inspector.has_table("materials"):
        return

    existing = {column["name"] for column in inspector.get_columns("materials")}
    migrations = {
        "source_key": "source_key VARCHAR(64) DEFAULT 'obsidian_vault' NOT NULL",
        "source_label": "source_label VARCHAR(128) DEFAULT 'Obsidian 素材库' NOT NULL",
        "source_type": "source_type VARCHAR(64) DEFAULT 'vault' NOT NULL",
        "source_priority": "source_priority INTEGER DEFAULT 0 NOT NULL",
        "metadata_json": "metadata_json TEXT DEFAULT '{}' NOT NULL",
    }

    with engine.begin() as connection:
        for column_name, ddl in migrations.items():
            if column_name not in existing:
                connection.execute(text(f"ALTER TABLE materials ADD COLUMN {ddl}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
