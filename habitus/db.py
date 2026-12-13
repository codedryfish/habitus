import json
import os
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .config import Config

Row = dict[str, Any]
DB = sqlite3.Connection


@contextmanager
def connect(config: Config, *, write: bool = False) -> Iterator[DB]:
    db = sqlite3.connect(config.data / "habitus.sqlite3", timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
    finally:
        db.close()


def migrate(config: Config) -> None:
    for folder in (
        config.data,
        config.data / "photos",
        config.data / "thumbs",
        config.data / "inbox" / "photos",
        config.data / "inbox" / "thumbs",
        config.renders,
    ):
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    (config.data / "egress.log").touch(exist_ok=True)
    with connect(config) as db:
        db.commit()
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("BEGIN IMMEDIATE")
        for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            version = int(path.stem.split("_")[0])
            if db.execute("PRAGMA user_version").fetchone()[0] >= version:
                continue
            statement = ""
            for line in path.read_text().splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    db.execute(statement)
                    statement = ""
            if statement.strip():
                raise ValueError(f"Incomplete migration {path.name}")
            db.execute(f"PRAGMA user_version={version}")


def atomic(path: Path, data: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def publish(path: Path, value: object) -> None:
    atomic(path, json.dumps(value, ensure_ascii=False, allow_nan=False).encode())


def rows(db: DB, query: str, *params: object) -> list[Row]:
    return [dict(row) for row in db.execute(query, params)]


def insert(db: DB, table: str, fields: Row) -> int:
    keys = ",".join(fields)
    placeholders = ",".join("?" for _ in fields)
    cursor = db.execute(
        f"INSERT INTO {table} ({keys}) VALUES ({placeholders})", tuple(fields.values())
    )
    return int(cursor.lastrowid or 0)


def update(db: DB, table: str, key: int, fields: Row) -> None:
    cols = ",".join(f"{name}=?" for name in fields)
    db.execute(f"UPDATE {table} SET {cols} WHERE id=?", (*fields.values(), key))


class Missing(ValueError):
    pass


def find(db: DB, table: str, key: str | int) -> Row:
    col = "slug" if table == "items" else "id"
    row = db.execute(f"SELECT * FROM {table} WHERE {col}=?", (key,)).fetchone()
    if row is None:
        raise Missing(f"No such {table} entry: {key}")
    return dict(row)
