from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from database import create_repository, ensure_mysql_database


APP_DIR = Path(__file__).resolve().parent
load_dotenv(APP_DIR / ".env")


def load_sqlite_state(sqlite_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    try:
        categories = [
            dict(row)
            for row in conn.execute(
                "SELECT id, name, type FROM categories ORDER BY id ASC"
            ).fetchall()
        ]
        transactions = [
            dict(row)
            for row in conn.execute(
                """
                SELECT id, date, category, name, user_note, type, amount, raw_text, created_at, updated_at
                FROM transactions
                ORDER BY id ASC
                """
            ).fetchall()
        ]
    finally:
        conn.close()

    return categories, transactions


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Copy the current SQLite finance data into the configured MySQL database."
    )
    parser.add_argument(
        "--sqlite-path",
        default="finance_tracker.db",
        help="Path to the source SQLite database file. Default: finance_tracker.db",
    )
    args = parser.parse_args()

    sqlite_path = Path(args.sqlite_path)
    if not sqlite_path.is_absolute():
        sqlite_path = (APP_DIR / sqlite_path).resolve()
    if not sqlite_path.exists():
        raise SystemExit(f"SQLite file not found: {sqlite_path}")

    repository = create_repository(APP_DIR)
    if repository.config.engine != "mysql":
        raise SystemExit("Set DB_ENGINE=mysql before running this migration script.")

    categories, transactions = load_sqlite_state(sqlite_path)

    ensure_mysql_database(repository.config)
    repository.init_db()
    repository.replace_transactions_and_categories(
        [{"name": item["name"], "type": item["type"]} for item in categories],
        [
            {
                "date": item["date"],
                "category": item["category"],
                "name": item["name"],
                "user_note": item.get("user_note", ""),
                "type": item["type"],
                "amount": float(item["amount"]),
                "raw_text": item.get("raw_text", ""),
                "created_at": item.get("created_at"),
                "updated_at": item.get("updated_at"),
            }
            for item in transactions
        ],
    )

    print(f"Migrated {len(categories)} categories and {len(transactions)} transactions.")
    print(
        "Target MySQL database:",
        f"{repository.config.mysql_user}@{repository.config.mysql_host}:{repository.config.mysql_port}/{repository.config.mysql_database}",
    )


if __name__ == "__main__":
    main()
