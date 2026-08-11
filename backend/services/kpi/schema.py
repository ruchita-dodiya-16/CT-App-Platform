"""
Employee KPI database schema and connection management.
Uses SQLite with parameterized queries throughout.
"""

import sqlite3
from pathlib import Path

DB_DIR = Path(__file__).resolve().parent / "data"
DB_PATH = DB_DIR / "employee_kpi.db"


def get_connection() -> sqlite3.Connection:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def create_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS departments (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT    NOT NULL UNIQUE,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS employees (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_code   TEXT    NOT NULL UNIQUE,
            first_name      TEXT    NOT NULL,
            last_name       TEXT    NOT NULL,
            department_id   INTEGER NOT NULL REFERENCES departments(id),
            role            TEXT    NOT NULL,
            hire_date       TEXT    NOT NULL,
            is_active       INTEGER NOT NULL DEFAULT 1,
            created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS kpi_records (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id             INTEGER NOT NULL REFERENCES employees(id),
            period                  TEXT    NOT NULL,  -- YYYY-MM format
            tasks_completed         INTEGER NOT NULL CHECK(tasks_completed >= 0),
            code_reviews            INTEGER NOT NULL CHECK(code_reviews >= 0),
            on_time_delivery_pct    REAL    NOT NULL CHECK(on_time_delivery_pct BETWEEN 0 AND 100),
            customer_satisfaction   REAL    NOT NULL CHECK(customer_satisfaction BETWEEN 0 AND 5),
            attendance_pct          REAL    NOT NULL CHECK(attendance_pct BETWEEN 0 AND 100),
            bugs_resolved           INTEGER NOT NULL CHECK(bugs_resolved >= 0),
            created_at              TEXT    NOT NULL DEFAULT (datetime('now')),
            UNIQUE(employee_id, period)
        );

        CREATE INDEX IF NOT EXISTS idx_kpi_employee  ON kpi_records(employee_id);
        CREATE INDEX IF NOT EXISTS idx_kpi_period    ON kpi_records(period);
        CREATE INDEX IF NOT EXISTS idx_emp_dept      ON employees(department_id);
    """)
