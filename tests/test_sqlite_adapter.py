"""End-to-end SQLite tests: real file, real introspection, real read-only guard."""

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from querymind.adapters import MySQLAdapter, PostgreSQLAdapter, SQLiteAdapter, build_adapter
from querymind.cli import app
from querymind.config import DBConfig, load_settings
from querymind.errors import ConfigError, DatabaseError
from querymind.safety import validate

runner = CliRunner()

SHOP_SQL = """
CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(id),
    total REAL
);
CREATE INDEX idx_orders_customer ON orders(customer_id);
INSERT INTO customers (id, name, country) VALUES (1, 'Ada', 'GB'), (2, 'Bo', 'SE');
INSERT INTO orders (id, customer_id, total) VALUES (1, 1, 12.5), (2, 1, 7.0), (3, 2, 3.25);
"""


def _seed(path: Path, script: str) -> None:
    """Seed with plain sqlite3: the adapter itself is read-only on purpose."""
    conn = sqlite3.connect(path)
    conn.executescript(script)
    conn.commit()
    conn.close()


@pytest.fixture
def shop_db(project):
    path = project / "shop.db"
    _seed(path, SHOP_SQL)
    return path


def test_sqlite_adapter_lifecycle_and_introspection(tmp_path: Path):
    db_file = tmp_path / "test.db"
    _seed(db_file, """
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT);
        CREATE TABLE posts (id INTEGER PRIMARY KEY, user_id INTEGER, title TEXT,
                            FOREIGN KEY(user_id) REFERENCES users(id));
        INSERT INTO users VALUES (1, 'Alice', 'alice@example.com'), (2, 'Bob', 'bob@example.com');
        INSERT INTO posts VALUES (10, 1, 'Hello World'), (20, 1, 'Second Post');
    """)
    adapter = SQLiteAdapter(db_file)
    with adapter:
        schema = adapter.introspect()
        assert "users" in schema.tables
        assert "posts" in schema.tables
        assert schema.get("users").column_names() == ["id", "name", "email"]
        assert len(schema.get("posts").foreign_keys) == 1
        assert schema.get("posts").foreign_keys[0].ref_table == "users"

        res = adapter.execute_readonly("SELECT * FROM users ORDER BY id", 10)
        assert len(res.rows) == 2
        assert res.columns == ["id", "name", "email"]

        plan = adapter.explain("SELECT * FROM users WHERE name = 'Alice'")
        assert plan.ok is True

        samples = adapter.sample_rows("users", 2)
        assert len(samples.rows) == 2
        dist = adapter.distinct_values("users", "name", 5)
        assert sorted(dist) == ["Alice", "Bob"]


def test_build_adapter_picks_engine():
    assert isinstance(build_adapter(DBConfig("h", 3306, "u", "p", "db")), MySQLAdapter)
    assert isinstance(build_adapter(DBConfig("h", 5432, "u", "p", "db", "postgres")),
                      PostgreSQLAdapter)
    assert isinstance(build_adapter(DBConfig("", 0, "", "", "main", "sqlite", ":memory:")),
                      SQLiteAdapter)


def test_introspection_finds_columns_and_foreign_keys(shop_db, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DB_URL", f"sqlite:///{shop_db.as_posix()}")
    settings = load_settings()
    assert settings.db_config().dialect == "sqlite"
    with build_adapter(settings.db_config()) as adapter:
        schema = adapter.introspect()
        assert set(schema.table_names) == {"customers", "orders"}
        orders = schema.get("orders")
        assert orders.column_names() == ["id", "customer_id", "total"]
        assert orders.foreign_keys[0].ref_table == "customers"
        assert any("idx_orders_customer" in idx for idx in orders.indexes)
        assert schema.get("customers").columns[0].primary_key is True


def test_validator_and_execution_round_trip(shop_db, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DB_URL", f"sqlite:///{shop_db.as_posix()}")
    settings = load_settings()
    with build_adapter(settings.db_config()) as adapter:
        schema = adapter.introspect()
        checked = validate(
            "SELECT c.name, SUM(o.total) AS spent FROM customers c "
            "JOIN orders o ON o.customer_id = c.id GROUP BY c.name ORDER BY spent DESC",
            set(schema.table_names), schema.database, adapter.dialect, 200,
        )
        assert checked.limit_applied is True  # row cap injected
        assert adapter.explain(checked.sql).ok is True
        res = adapter.execute_readonly(checked.sql, 200)
    assert res.columns == ["name", "spent"]
    assert res.rows[0][0] == "Ada"


def test_aggregate_query_runs_through_cli_run(shop_db, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DB_URL", f"sqlite:///{shop_db.as_posix()}")
    r = runner.invoke(app, ["run", "SELECT COUNT(*) AS orders FROM orders"])
    assert r.exit_code == 0, r.output
    assert "orders" in r.output


def test_cli_schema_shows_sqlite_tables(shop_db, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DB_URL", f"sqlite:///{shop_db.as_posix()}")
    r = runner.invoke(app, ["schema"])
    assert r.exit_code == 0, r.output
    assert "customers" in r.output and "orders" in r.output


def test_engine_blocks_writes_even_if_validation_is_bypassed(shop_db, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DB_URL", f"sqlite:///{shop_db.as_posix()}")
    with build_adapter(load_settings().db_config()) as adapter:
        adapter.introspect()
        with pytest.raises(DatabaseError):
            adapter.execute_readonly("DELETE FROM customers", 10)
        res = adapter.execute_readonly("SELECT COUNT(*) FROM customers", 10)
    assert res.rows[0][0] == 2


def test_write_command_refuses_non_mysql(shop_db, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DB_URL", f"sqlite:///{shop_db.as_posix()}")
    r = runner.invoke(app, ["write", "DELETE FROM customers"])
    assert r.exit_code == 1
    assert "MySQL only" in r.output


def test_missing_sqlite_file_is_actionable(project, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DB_URL", "sqlite:///./nope.db")
    with pytest.raises(DatabaseError, match="not found"):
        with build_adapter(load_settings().db_config()) as adapter:
            adapter.introspect()


def test_postgres_without_reachable_server_fails_cleanly(project, monkeypatch):
    monkeypatch.setenv("QUERYMIND_DB_URL", "postgresql://u:p@127.0.0.1:1/app")
    with pytest.raises(DatabaseError):
        with build_adapter(load_settings().db_config()):
            pass


def test_no_database_still_actionable(project):
    with pytest.raises(ConfigError, match="querymind init"):
        load_settings().db_config()


def test_demo_builder_makes_a_usable_readonly_copy(tmp_path):
    root = Path(__file__).resolve().parents[1]
    out = tmp_path / "shop.db"
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "build_sqlite_demo.py"),
         "--out", str(out), "--force"],
        capture_output=True, text=True, cwd=root,
    )
    assert proc.returncode == 0, proc.stderr

    adapter = SQLiteAdapter(out)
    with adapter:
        schema = adapter.introspect()
        assert set(schema.table_names) == {
            "categories", "customers", "orders", "order_items", "products", "reviews"}
        assert "querymind_comments" not in schema.tables  # side table is hidden
        status_col = next(c for c in schema.get("orders").columns if c.name == "status")
        assert "revenue" in status_col.comment
        assert schema.get("categories").comment == "Two-level product category tree"
        res = adapter.execute_readonly("SELECT COUNT(*) FROM orders", 10)
        assert res.rows[0][0] > 0


def test_demo_builder_will_not_clobber_without_force(tmp_path):
    root = Path(__file__).resolve().parents[1]
    out = tmp_path / "shop.db"
    out.write_text("not a database")  # placeholder file
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "build_sqlite_demo.py"), "--out", str(out)],
        capture_output=True, text=True, cwd=root,
    )
    assert proc.returncode == 1
    assert "--force" in proc.stdout
    assert out.read_text() == "not a database"
