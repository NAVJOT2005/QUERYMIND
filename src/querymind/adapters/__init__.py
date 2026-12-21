"""Database adapters package."""

from querymind.adapters.base import (
    Column,
    DatabaseAdapter,
    ForeignKey,
    PlanInfo,
    QueryResult,
    Schema,
    Table,
)
from querymind.adapters.mysql import MySQLAdapter
from querymind.adapters.postgres import PostgreSQLAdapter
from querymind.adapters.sqlite import SQLiteAdapter
from querymind.config import DBConfig


def build_adapter(cfg: DBConfig, timeout_s: int = 10) -> DatabaseAdapter:
    """Return the adapter for a DBConfig. One place decides which engine is used."""
    if cfg.dialect == "sqlite":
        return SQLiteAdapter(cfg.path or ":memory:", timeout_s=timeout_s)
    if cfg.dialect == "postgres":
        return PostgreSQLAdapter(cfg, timeout_s=timeout_s)
    return MySQLAdapter(cfg, timeout_s=timeout_s)


__all__ = [
    "Column",
    "DatabaseAdapter",
    "ForeignKey",
    "MySQLAdapter",
    "PlanInfo",
    "PostgreSQLAdapter",
    "QueryResult",
    "SQLiteAdapter",
    "Schema",
    "Table",
    "build_adapter",
]
