"""Build demo/shop.db: a read-only SQLite copy of the MySQL shop demo.

Why this exists: the SQLite path gives a zero-setup demo (no Docker, no server), which is
what the quick start, the benchmark and the hosted demo all need.

What it does:
  1. Reads demo/01_shop.sql (MySQL dialect).
  2. Rewrites the DDL for SQLite (no ENUM, no inline COMMENT, no inline INDEX).
  3. Loads the rows and creates the same indexes.
  4. Stores table and column comments in `querymind_comments`, because SQLite has no
     COMMENT syntax. The SQLite adapter attaches them to the schema and hides the table.

Run:  python scripts/build_sqlite_demo.py [--out demo/shop.db] [--force]
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

import sqlglot
from sqlglot import exp

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "demo" / "01_shop.sql"
DEFAULT_OUT = ROOT / "demo" / "shop.db"
COMMENTS_TABLE = "querymind_comments"

NON_COLUMN_WORDS = {"CONSTRAINT", "INDEX", "KEY", "PRIMARY", "FOREIGN", "UNIQUE", "CHECK"}
INDEX_RE = re.compile(r",\s*INDEX\s+(\w+)\s*\(([^)]*)\)")
COMMENT_RE = re.compile(r"\s+COMMENT\s+'(?:[^']|'')*'")
ENUM_RE = re.compile(r"ENUM\s*\([^)]*\)")
SIZED_TYPE_RE = re.compile(
    r"\b(TEXT|INTEGER|REAL|BLOB|NUMERIC|VARCHAR|CHAR|DECIMAL|TINYINT|INT)\s*\(\s*\d+(\s*,\s*\d+)?\s*\)"
)


def extract_comments(ddl: str) -> tuple[dict[str, str], list[tuple[str, str, str]]]:
    """Return ({table: comment}, [(table, column, comment)]) from the MySQL DDL text."""
    table_comments: dict[str, str] = {}
    column_comments: list[tuple[str, str, str]] = []
    current: str | None = None
    last_column: str | None = None

    for line in ddl.splitlines():
        m = re.match(r"\s*CREATE TABLE (\w+)", line)
        if m:
            current, last_column = m.group(1), None
            continue
        if current is None:
            continue

        m = re.match(r"\)\s*COMMENT\s*=\s*'([^']*)'", line)
        if m:
            table_comments[current] = m.group(1)
            continue

        m = re.match(r"\s+(\w+)\s+[A-Za-z].*?COMMENT\s+'([^']*)'", line)
        if m and m.group(1).upper() not in NON_COLUMN_WORDS:
            last_column = m.group(1)
            column_comments.append((current, last_column, m.group(2)))
            continue

        # A COMMENT clause can wrap onto its own line (see orders.status in the demo DDL).
        m = re.match(r"\s+COMMENT\s+'([^']*)'", line)
        if m and last_column:
            column_comments.append((current, last_column, m.group(1)))
            continue

        m = re.match(r"\s+(\w+)\s+[A-Za-z]", line)
        if m and m.group(1).upper() not in NON_COLUMN_WORDS:
            last_column = m.group(1)

    return table_comments, column_comments


def convert_create(sql: str) -> tuple[str, list[str]]:
    """Rewrite one MySQL CREATE TABLE statement for SQLite. Return (sql, index statements)."""
    m = re.match(r"CREATE TABLE (\w+)", sql)
    table = m.group(1) if m else ""
    indexes = [f"CREATE INDEX {im.group(1)} ON {table} ({im.group(2).strip()})"
               for im in INDEX_RE.finditer(sql)]
    sql = INDEX_RE.sub("", sql)
    sql = COMMENT_RE.sub("", sql)
    sql = ENUM_RE.sub("TEXT", sql)
    sql = SIZED_TYPE_RE.sub(r"\1", sql)
    return sql, indexes


def build(out: Path) -> dict[str, int]:
    if not SRC.is_file():
        raise SystemExit(f"Missing {SRC}. Run scripts/gen_demo_sql.py first.")

    source = SRC.read_text(encoding="utf-8")
    table_comments, column_comments = extract_comments(source)
    statements = [s for s in sqlglot.parse(source, read="mysql") if s is not None]

    if out.exists():
        out.unlink()
    conn = sqlite3.connect(out)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        for stmt in statements:
            kind = (stmt.args.get("kind") or "").upper()
            if isinstance(stmt, exp.Create) and kind == "TABLE":
                ddl, indexes = convert_create(stmt.sql(dialect="sqlite"))
                conn.execute(ddl)
                for idx in indexes:
                    conn.execute(idx)
            elif isinstance(stmt, exp.Insert):
                conn.execute(stmt.sql(dialect="sqlite"))
            # CREATE DATABASE / USE / DROP DATABASE do not apply to SQLite.

        conn.execute(
            f"CREATE TABLE {COMMENTS_TABLE} "
            "(table_name TEXT NOT NULL, column_name TEXT NOT NULL DEFAULT '', comment TEXT NOT NULL)"
        )
        conn.executemany(
            f"INSERT INTO {COMMENTS_TABLE} (table_name, column_name, comment) VALUES (?, '', ?)",
            sorted(table_comments.items()),
        )
        conn.executemany(
            f"INSERT INTO {COMMENTS_TABLE} (table_name, column_name, comment) VALUES (?, ?, ?)",
            column_comments,
        )
        conn.commit()

        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name <> ? ORDER BY name",
            (COMMENTS_TABLE,),
        )]
        return {name: conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                for name in names}
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a SQLite copy of the shop demo.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output .db path.")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing file.")
    args = parser.parse_args(argv)

    out = args.out if args.out.is_absolute() else (ROOT / args.out)
    if out.exists() and not args.force:
        print(f"{out} already exists. Pass --force to rebuild it.")
        return 1

    counts = build(out)
    print(f"Built {out}")
    for name, count in counts.items():
        print(f"  {name}: {count} rows")
    try:
        shown = out.relative_to(ROOT).as_posix()
    except ValueError:  # --out pointed outside the repo
        shown = out.as_posix()
    print("\nNow try:")
    print(f'  export QUERYMIND_DB_URL=sqlite:///{shown}')
    print('  querymind ask "which countries bring in the most revenue?"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
