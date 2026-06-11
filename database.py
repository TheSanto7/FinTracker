from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator, Mapping

try:
    import pymysql
    from pymysql.cursors import DictCursor
except ImportError:  # pragma: no cover
    pymysql = None
    DictCursor = None


DEFAULT_CATEGORIES = [
    ("Food", "expense"),
    ("Travel", "expense"),
    ("Shopping", "expense"),
    ("Healthcare", "expense"),
    ("Entertainment", "expense"),
    ("Utilities", "expense"),
    ("Rent", "expense"),
    ("Miscellaneous", "expense"),
    ("Salary", "income"),
    ("Freelance", "income"),
    ("Investment", "income"),
    ("Business", "income"),
    ("Gift", "income"),
    ("Income", "income"),
]

SQLITE_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        type TEXT NOT NULL CHECK (type IN ('income', 'expense', 'both'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        category TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        user_note TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        type TEXT NOT NULL CHECK (type IN ('income', 'expense')),
        amount REAL NOT NULL CHECK (amount >= 0),
        raw_text TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
)

MYSQL_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS categories (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(255) NOT NULL UNIQUE,
        type ENUM('income', 'expense', 'both') NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS transactions (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        date DATE NOT NULL,
        category VARCHAR(255) NOT NULL,
        name VARCHAR(500) NOT NULL DEFAULT '',
        user_note TEXT NOT NULL,
        notes TEXT NOT NULL,
        type ENUM('income', 'expense') NOT NULL,
        amount DECIMAL(12, 2) NOT NULL,
        raw_text LONGTEXT NOT NULL,
        created_at VARCHAR(32) NOT NULL,
        updated_at VARCHAR(32) NOT NULL,
        INDEX idx_transactions_date (date),
        INDEX idx_transactions_category (category),
        INDEX idx_transactions_type (type),
        UNIQUE KEY uq_transactions_date_name_amount (date, name, amount)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
)


class RepositoryError(Exception):
    """Base error for repository operations."""


class RepositoryConflictError(RepositoryError):
    """Raised when a write violates a uniqueness constraint."""


class RepositoryConfigurationError(RepositoryError):
    """Raised when the database backend is misconfigured."""


INTEGRITY_ERRORS: tuple[type[BaseException], ...] = (sqlite3.IntegrityError,)
if pymysql is not None:
    INTEGRITY_ERRORS = INTEGRITY_ERRORS + (pymysql.err.IntegrityError,)


@dataclass(frozen=True)
class DatabaseConfig:
    engine: str
    sqlite_path: Path
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_database: str = "finance_tracker"

    @classmethod
    def from_env(cls, app_dir: Path) -> "DatabaseConfig":
        engine = os.getenv("DB_ENGINE", os.getenv("DB_BACKEND", "sqlite")).strip().lower() or "sqlite"
        if engine not in {"sqlite", "mysql"}:
            raise RepositoryConfigurationError("DB_ENGINE must be either 'sqlite' or 'mysql'.")

        sqlite_path = Path(os.getenv("SQLITE_DB_PATH", "finance_tracker.db"))
        if not sqlite_path.is_absolute():
            sqlite_path = (app_dir / sqlite_path).resolve()

        return cls(
            engine=engine,
            sqlite_path=sqlite_path,
            mysql_host=os.getenv("MYSQL_HOST", "127.0.0.1"),
            mysql_port=int(os.getenv("MYSQL_PORT", "3306")),
            mysql_user=os.getenv("MYSQL_USER", "root"),
            mysql_password=os.getenv("MYSQL_PASSWORD", ""),
            mysql_database=os.getenv("MYSQL_DATABASE", "finance_tracker"),
        )


def ensure_mysql_database(config: DatabaseConfig) -> None:
    if config.engine != "mysql":
        return
    if pymysql is None:  # pragma: no cover
        raise RepositoryConfigurationError("PyMySQL is not installed. Run 'pip install -r requirements.txt'.")

    conn = pymysql.connect(
        host=config.mysql_host,
        port=config.mysql_port,
        user=config.mysql_user,
        password=config.mysql_password,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{config.mysql_database}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        conn.close()


def utc_now() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def serialize_transaction(row: Mapping[str, Any]) -> dict[str, Any]:
    def convert(value: Any) -> Any:
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, datetime):
            return value.replace(microsecond=0).isoformat()
        if isinstance(value, date):
            return value.isoformat()
        return value

    payload = {key: convert(value) for key, value in dict(row).items()}
    payload["amount"] = float(payload["amount"])
    payload["note"] = str(payload.get("user_note") or payload.get("notes") or "").strip()
    return payload


class SQLRepository:
    def __init__(self, config: DatabaseConfig) -> None:
        self.config = config
        self.placeholder = "?" if config.engine == "sqlite" else "%s"

    @contextmanager
    def connect(self) -> Iterator[Any]:
        if self.config.engine == "sqlite":
            conn = sqlite3.connect(self.config.sqlite_path)
            conn.row_factory = sqlite3.Row
        else:
            if pymysql is None:  # pragma: no cover
                raise RepositoryConfigurationError("PyMySQL is not installed. Run 'pip install -r requirements.txt'.")
            conn = pymysql.connect(
                host=self.config.mysql_host,
                port=self.config.mysql_port,
                user=self.config.mysql_user,
                password=self.config.mysql_password,
                database=self.config.mysql_database,
                charset="utf8mb4",
                autocommit=False,
                cursorclass=DictCursor,
            )

        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def cursor(self, conn: Any) -> Iterator[Any]:
        cursor = conn.cursor()
        try:
            yield cursor
        finally:
            cursor.close()

    def _dict_row(self, row: Any) -> dict[str, Any]:
        if row is None:
            return {}
        return dict(row)

    def _ensure_sqlite_transaction_schema(self, cursor: Any) -> None:
        cursor.execute("PRAGMA table_info(transactions)")
        columns = {row["name"] for row in cursor.fetchall()}

        if "notes" not in columns:
            cursor.execute("ALTER TABLE transactions ADD COLUMN notes TEXT NOT NULL DEFAULT ''")

        cursor.execute(
            """
            DELETE FROM transactions
            WHERE id NOT IN (
                SELECT MIN(id)
                FROM transactions
                GROUP BY date, name, amount
            )
            """
        )
        cursor.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_transactions_date_name_amount
            ON transactions (date, name, amount)
            """
        )
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions (date)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_transactions_category ON transactions (category)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_transactions_type ON transactions (type)")

    def _ensure_mysql_transaction_schema(self, cursor: Any) -> None:
        cursor.execute(
            """
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'transactions'
            """,
            (self.config.mysql_database,),
        )
        columns = {row["COLUMN_NAME"] for row in cursor.fetchall()}

        if "notes" not in columns:
            cursor.execute("ALTER TABLE transactions ADD COLUMN notes TEXT NOT NULL AFTER user_note")
        else:
            cursor.execute("UPDATE transactions SET notes = '' WHERE notes IS NULL")

        cursor.execute(
            """
            DELETE t1
            FROM transactions t1
            INNER JOIN transactions t2
                ON t1.date = t2.date
               AND t1.name = t2.name
               AND t1.amount = t2.amount
               AND t1.id > t2.id
            """
        )
        cursor.execute("SHOW INDEX FROM transactions WHERE Key_name = 'uq_transactions_date_name_amount'")
        if not cursor.fetchone():
            cursor.execute(
                """
                ALTER TABLE transactions
                ADD UNIQUE KEY uq_transactions_date_name_amount (date, name, amount)
                """
            )

    def _build_transaction_filters(self, filters: Mapping[str, Any] | None = None) -> tuple[str, list[Any]]:
        filters = filters or {}
        clauses: list[str] = []
        params: list[Any] = []

        tx_type = str(filters.get("type") or "").strip().lower()
        if tx_type in {"income", "expense"}:
            clauses.append(f"type = {self.placeholder}")
            params.append(tx_type)

        query = str(filters.get("search") or "").strip().lower()
        if query:
            like_value = f"%{query}%"
            clauses.append(
                "("
                f"LOWER(category) LIKE {self.placeholder} OR "
                f"LOWER(name) LIKE {self.placeholder} OR "
                f"LOWER(user_note) LIKE {self.placeholder} OR "
                f"LOWER(notes) LIKE {self.placeholder} OR "
                f"LOWER(date) LIKE {self.placeholder}"
                ")"
            )
            params.extend([like_value, like_value, like_value, like_value, like_value])

        where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_clause, params

    def _get_transaction_by_id(self, conn: Any, transaction_id: int) -> dict[str, Any] | None:
        with self.cursor(conn) as cursor:
            cursor.execute(
                """
                SELECT id, date, category, name, user_note, notes, type, amount, raw_text, created_at, updated_at
                FROM transactions
                WHERE id = ?
                """ if self.config.engine == "sqlite" else """
                SELECT id, date, category, name, user_note, notes, type, amount, raw_text, created_at, updated_at
                FROM transactions
                WHERE id = %s
                """,
                (transaction_id,),
            )
            row = cursor.fetchone()
        return serialize_transaction(row) if row else None

    def init_db(self) -> None:
        statements = SQLITE_SCHEMA_STATEMENTS if self.config.engine == "sqlite" else MYSQL_SCHEMA_STATEMENTS
        with self.connect() as conn:
            with self.cursor(conn) as cursor:
                for statement in statements:
                    cursor.execute(statement)

                if self.config.engine == "sqlite":
                    self._ensure_sqlite_transaction_schema(cursor)
                else:
                    self._ensure_mysql_transaction_schema(cursor)

                cursor.execute("SELECT COUNT(*) AS count FROM categories")
                existing = self._dict_row(cursor.fetchone())
                if int(existing.get("count", 0)) == 0:
                    cursor.executemany(
                        f"INSERT INTO categories (name, type) VALUES ({self.placeholder}, {self.placeholder})",
                        DEFAULT_CATEGORIES,
                    )

    def list_categories(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            with self.cursor(conn) as cursor:
                cursor.execute("SELECT id, name, type FROM categories ORDER BY name ASC")
                rows = cursor.fetchall()
        return [dict(row) for row in rows]

    def add_category(self, name: str, category_type: str) -> dict[str, Any]:
        try:
            with self.connect() as conn:
                with self.cursor(conn) as cursor:
                    cursor.execute(
                        f"INSERT INTO categories (name, type) VALUES ({self.placeholder}, {self.placeholder})",
                        (name, category_type),
                    )
                    category_id = int(cursor.lastrowid)

                with self.cursor(conn) as cursor:
                    cursor.execute(
                        f"SELECT id, name, type FROM categories WHERE id = {self.placeholder}",
                        (category_id,),
                    )
                    row = cursor.fetchone()
            return dict(row) if row else {}
        except INTEGRITY_ERRORS as exc:
            raise RepositoryConflictError("Category already exists") from exc

    def delete_category(self, category_id: int) -> None:
        with self.connect() as conn:
            with self.cursor(conn) as cursor:
                cursor.execute(
                    f"DELETE FROM categories WHERE id = {self.placeholder}",
                    (category_id,),
                )

    def list_transactions(self, filters: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        where_clause, params = self._build_transaction_filters(filters)
        with self.connect() as conn:
            with self.cursor(conn) as cursor:
                cursor.execute(
                    """
                    SELECT id, date, category, name, user_note, notes, type, amount, raw_text, created_at, updated_at
                    FROM transactions
                    """ + where_clause + """
                    ORDER BY date DESC, id DESC
                    """,
                    params,
                )
                rows = cursor.fetchall()
        return [serialize_transaction(row) for row in rows]

    def get_transaction_totals(self, filters: Mapping[str, Any] | None = None) -> dict[str, Any]:
        where_clause, params = self._build_transaction_filters(filters)
        with self.connect() as conn:
            with self.cursor(conn) as cursor:
                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0) AS income,
                        COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS expense,
                        COUNT(*) AS total_transactions
                    FROM transactions
                    """ + where_clause,
                    params,
                )
                row = self._dict_row(cursor.fetchone())

        income = float(row.get("income", 0) or 0)
        expense = float(row.get("expense", 0) or 0)
        return {
            "income": income,
            "expense": expense,
            "balance": income - expense,
            "total_transactions": int(row.get("total_transactions", 0) or 0),
        }

    def get_transaction(self, transaction_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            return self._get_transaction_by_id(conn, transaction_id)

    def _find_duplicate_transaction(
        self,
        conn: Any,
        payload: Mapping[str, Any],
        ignore_transaction_id: int | None = None,
    ) -> dict[str, Any] | None:
        query = (
            """
            SELECT id, date, category, name, user_note, notes, type, amount, raw_text, created_at, updated_at
            FROM transactions
            WHERE date = ? AND name = ? AND amount = ?
            """
            if self.config.engine == "sqlite"
            else
            """
            SELECT id, date, category, name, user_note, notes, type, amount, raw_text, created_at, updated_at
            FROM transactions
            WHERE date = %s AND name = %s AND amount = %s
            """
        )
        params: list[Any] = [payload["date"], payload["name"], payload["amount"]]

        if ignore_transaction_id is not None:
            query += f" AND id <> {self.placeholder}"
            params.append(ignore_transaction_id)

        query += " LIMIT 1"

        with self.cursor(conn) as cursor:
            cursor.execute(query, params)
            row = cursor.fetchone()
        return serialize_transaction(row) if row else None

    def create_transaction(self, payload: dict[str, Any], *, skip_duplicates: bool = False) -> dict[str, Any]:
        now = utc_now()
        print(f"[DB CREATE] date={payload['date']}, category={payload['category'][:30]}, name={payload['name'][:50]}, amount={payload['amount']}, type={payload['type']}")
        with self.connect() as conn:
            duplicate = self._find_duplicate_transaction(conn, payload)
            if duplicate:
                if skip_duplicates:
                    return duplicate
                raise RepositoryConflictError("Duplicate transaction already exists for the same date, name, and amount")
            with self.cursor(conn) as cursor:
                cursor.execute(
                    f"""
                    INSERT INTO transactions (date, category, name, user_note, notes, type, amount, raw_text, created_at, updated_at)
                    VALUES ({self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder})
                    """,
                    (
                        payload["date"],
                        payload["category"],
                        payload["name"],
                        payload.get("user_note", ""),
                        payload.get("notes", ""),
                        payload["type"],
                        payload["amount"],
                        payload.get("raw_text", ""),
                        now,
                        now,
                    ),
                )
                transaction_id = int(cursor.lastrowid)
                print(f"[DB CREATED] Transaction ID {transaction_id}")
            row = self._get_transaction_by_id(conn, transaction_id)
        if row is None:
            raise RepositoryError("Created transaction could not be reloaded.")
        return row

    def create_transactions_bulk(self, payloads: list[dict[str, Any]]) -> dict[str, Any]:
        now = utc_now()
        inserted: list[dict[str, Any]] = []
        duplicates: list[dict[str, Any]] = []

        with self.connect() as conn:
            for payload in payloads:
                duplicate = self._find_duplicate_transaction(conn, payload)
                if duplicate:
                    duplicates.append(duplicate)
                    continue

                with self.cursor(conn) as cursor:
                    cursor.execute(
                        f"""
                        INSERT INTO transactions (date, category, name, user_note, notes, type, amount, raw_text, created_at, updated_at)
                        VALUES ({self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder})
                        """,
                        (
                            payload["date"],
                            payload["category"],
                            payload["name"],
                            payload.get("user_note", ""),
                            payload.get("notes", ""),
                            payload["type"],
                            payload["amount"],
                            payload.get("raw_text", ""),
                            now,
                            now,
                        ),
                    )
                    transaction_id = int(cursor.lastrowid)

                row = self._get_transaction_by_id(conn, transaction_id)
                if row is None:
                    raise RepositoryError("Imported transaction could not be reloaded.")
                inserted.append(row)

        return {
            "transactions": inserted,
            "duplicates": duplicates,
            "inserted_count": len(inserted),
            "duplicate_count": len(duplicates),
        }

    def update_transaction(self, transaction_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        current = self.get_transaction(transaction_id)
        if not current:
            return None

        merged = {**current, **payload}
        with self.connect() as conn:
            duplicate = self._find_duplicate_transaction(conn, merged, ignore_transaction_id=transaction_id)
            if duplicate:
                raise RepositoryConflictError("Duplicate transaction already exists for the same date, name, and amount")
            with self.cursor(conn) as cursor:
                cursor.execute(
                    f"""
                    UPDATE transactions
                    SET date = {self.placeholder},
                        category = {self.placeholder},
                        name = {self.placeholder},
                        user_note = {self.placeholder},
                        notes = {self.placeholder},
                        type = {self.placeholder},
                        amount = {self.placeholder},
                        raw_text = {self.placeholder},
                        updated_at = {self.placeholder}
                    WHERE id = {self.placeholder}
                    """,
                    (
                        merged["date"],
                        merged["category"],
                        merged["name"],
                        merged.get("user_note", ""),
                        merged.get("notes", ""),
                        merged["type"],
                        merged["amount"],
                        merged.get("raw_text", current.get("raw_text", "")),
                        utc_now(),
                        transaction_id,
                    ),
                )
            return self._get_transaction_by_id(conn, transaction_id)

    def delete_transaction(self, transaction_id: int) -> None:
        with self.connect() as conn:
            with self.cursor(conn) as cursor:
                cursor.execute(
                    f"DELETE FROM transactions WHERE id = {self.placeholder}",
                    (transaction_id,),
                )

    def clear_transactions(self) -> None:
        with self.connect() as conn:
            with self.cursor(conn) as cursor:
                cursor.execute("DELETE FROM transactions")

    def replace_transactions_and_categories(
        self,
        categories: list[dict[str, Any]],
        transactions: list[dict[str, Any]],
    ) -> None:
        with self.connect() as conn:
            with self.cursor(conn) as cursor:
                cursor.execute("DELETE FROM transactions")
                cursor.execute("DELETE FROM categories")
                cursor.executemany(
                    f"INSERT INTO categories (name, type) VALUES ({self.placeholder}, {self.placeholder})",
                    [(item["name"], item["type"]) for item in categories],
                )

                now = utc_now()
                cursor.executemany(
                    f"""
                    INSERT INTO transactions (date, category, name, user_note, notes, type, amount, raw_text, created_at, updated_at)
                    VALUES ({self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder}, {self.placeholder})
                    """,
                    [
                        (
                            item["date"],
                            item["category"],
                            item["name"],
                            item.get("user_note", ""),
                            item.get("notes", ""),
                            item["type"],
                            item["amount"],
                            item.get("raw_text", ""),
                            item.get("created_at", now),
                            item.get("updated_at", now),
                        )
                        for item in transactions
                    ],
                )


def create_repository(app_dir: Path) -> SQLRepository:
    return SQLRepository(DatabaseConfig.from_env(app_dir))
