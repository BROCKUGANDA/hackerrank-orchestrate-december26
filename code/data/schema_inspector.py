"""SQLite schema introspection used for data-quality checks and the data dictionary."""
from __future__ import annotations

import sqlite3
from pathlib import Path


def inspect_db(path: Path) -> dict:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = {}
        for (name,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall():
            cols = [
                {"name": r[1], "type": r[2], "pk": r[5]}
                for r in con.execute(f'PRAGMA table_info("{name}")').fetchall()
            ]
            idx = [r[1] for r in con.execute(f'PRAGMA index_list("{name}")').fetchall()]
            cnt = con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            tables[name] = {"columns": cols, "indexes": idx, "rows": cnt}
        return {"database": path.name, "tables": tables}
    finally:
        con.close()


def inspect_dataset(dataset_dir: Path) -> list[dict]:
    return [inspect_db(p) for p in sorted(dataset_dir.glob("*.sqlite"))]
