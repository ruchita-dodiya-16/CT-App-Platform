"""
Employee KPI service — seeds sample data and provides query functions
for dashboard consumption. All queries use parameterized statements.
"""

import json
import random
import sqlite3
from datetime import date

from .schema import create_tables, get_connection

DEPARTMENTS = ["Engineering", "Product", "Design", "Data Science"]

ROLES_BY_DEPT = {
    "Engineering": ["Software Engineer", "Senior Engineer", "Staff Engineer", "Engineering Manager", "SRE"],
    "Product": ["Product Manager", "Senior PM", "Product Analyst", "Growth PM", "TPM"],
    "Design": ["UI Designer", "UX Researcher", "Design Lead", "Visual Designer", "Content Designer"],
    "Data Science": ["Data Scientist", "ML Engineer", "Data Analyst", "Analytics Lead", "Research Scientist"],
}

FIRST_NAMES = [
    "Alex",
    "Jordan",
    "Morgan",
    "Casey",
    "Riley",
    "Taylor",
    "Quinn",
    "Avery",
    "Sage",
    "Rowan",
    "Jamie",
    "Dakota",
    "Reese",
    "Harper",
    "Finley",
    "Cameron",
    "Blake",
    "Skyler",
    "Drew",
    "Emery",
]

LAST_NAMES = [
    "Chen",
    "Patel",
    "Kim",
    "Andersen",
    "Reeves",
    "Nakamura",
    "Okafor",
    "Larsson",
    "Costa",
    "Dubois",
    "Moreno",
    "Tanaka",
    "Novak",
    "Ali",
    "Fischer",
    "Santos",
    "Park",
    "Johansson",
    "Gupta",
    "Fernandez",
]

PERIODS = [f"2025-{m:02d}" for m in range(1, 13)] + [f"2026-{m:02d}" for m in range(1, 6)]


def _already_seeded(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT COUNT(*) AS cnt FROM employees").fetchone()
    return row["cnt"] > 0


def seed_sample_data(conn: sqlite3.Connection) -> None:
    if _already_seeded(conn):
        return

    for dept in DEPARTMENTS:
        conn.execute("INSERT INTO departments (name) VALUES (?)", (dept,))

    dept_rows = conn.execute("SELECT id, name FROM departments").fetchall()
    dept_map = {r["name"]: r["id"] for r in dept_rows}

    random.seed(42)
    emp_id_counter = 0
    for dept_name, dept_id in dept_map.items():
        roles = ROLES_BY_DEPT[dept_name]
        count = 5
        for i in range(count):
            emp_id_counter += 1
            fname = FIRST_NAMES[emp_id_counter - 1]
            lname = LAST_NAMES[emp_id_counter - 1]
            role = roles[i % len(roles)]
            hire_year = random.randint(2019, 2024)
            hire_month = random.randint(1, 12)
            hire_day = random.randint(1, 28)
            conn.execute(
                """INSERT INTO employees
                   (employee_code, first_name, last_name, department_id, role, hire_date)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    f"EMP-{emp_id_counter:04d}",
                    fname,
                    lname,
                    dept_id,
                    role,
                    date(hire_year, hire_month, hire_day).isoformat(),
                ),
            )

    employees = conn.execute("SELECT id, department_id FROM employees").fetchall()

    for emp in employees:
        for period in PERIODS:
            base_tasks = random.randint(8, 30)
            conn.execute(
                """INSERT INTO kpi_records
                   (employee_id, period, tasks_completed, code_reviews,
                    on_time_delivery_pct, customer_satisfaction, attendance_pct, bugs_resolved)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    emp["id"],
                    period,
                    base_tasks,
                    random.randint(2, 15),
                    round(random.uniform(70, 100), 1),
                    round(random.uniform(3.0, 5.0), 2),
                    round(random.uniform(85, 100), 1),
                    random.randint(0, 12),
                ),
            )

    conn.commit()


def query_summary_stats(conn: sqlite3.Connection) -> dict:
    row = conn.execute("""
        SELECT
            COUNT(DISTINCT e.id)                   AS total_employees,
            COUNT(DISTINCT e.department_id)         AS total_departments,
            ROUND(AVG(k.on_time_delivery_pct), 1)  AS avg_on_time,
            ROUND(AVG(k.customer_satisfaction), 2)  AS avg_csat,
            ROUND(AVG(k.attendance_pct), 1)         AS avg_attendance,
            SUM(k.tasks_completed)                  AS total_tasks,
            SUM(k.code_reviews)                     AS total_reviews,
            SUM(k.bugs_resolved)                    AS total_bugs
        FROM employees e
        JOIN kpi_records k ON k.employee_id = e.id
        WHERE e.is_active = 1
    """).fetchone()
    return dict(row)


def query_department_metrics(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT
            d.name                                  AS department,
            COUNT(DISTINCT e.id)                    AS headcount,
            ROUND(AVG(k.tasks_completed), 1)        AS avg_tasks,
            ROUND(AVG(k.code_reviews), 1)           AS avg_reviews,
            ROUND(AVG(k.on_time_delivery_pct), 1)   AS avg_on_time,
            ROUND(AVG(k.customer_satisfaction), 2)   AS avg_csat,
            ROUND(AVG(k.attendance_pct), 1)          AS avg_attendance,
            SUM(k.bugs_resolved)                     AS total_bugs
        FROM departments d
        JOIN employees e ON e.department_id = d.id
        JOIN kpi_records k ON k.employee_id = e.id
        WHERE e.is_active = 1
        GROUP BY d.name
        ORDER BY avg_csat DESC
    """).fetchall()
    return [dict(r) for r in rows]


def query_monthly_trends(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT
            k.period,
            ROUND(AVG(k.tasks_completed), 1)        AS avg_tasks,
            ROUND(AVG(k.code_reviews), 1)           AS avg_reviews,
            ROUND(AVG(k.on_time_delivery_pct), 1)   AS avg_on_time,
            ROUND(AVG(k.customer_satisfaction), 2)   AS avg_csat,
            ROUND(AVG(k.attendance_pct), 1)          AS avg_attendance
        FROM kpi_records k
        JOIN employees e ON e.id = k.employee_id
        WHERE e.is_active = 1
        GROUP BY k.period
        ORDER BY k.period
    """).fetchall()
    return [dict(r) for r in rows]


def query_top_performers(conn: sqlite3.Connection, limit: int = 10) -> list[dict]:
    if not isinstance(limit, int) or limit < 1 or limit > 100:
        limit = 10
    rows = conn.execute(
        """
        SELECT
            e.employee_code,
            e.first_name || ' ' || e.last_name      AS name,
            d.name                                    AS department,
            e.role,
            ROUND(AVG(k.tasks_completed), 1)          AS avg_tasks,
            ROUND(AVG(k.code_reviews), 1)             AS avg_reviews,
            ROUND(AVG(k.on_time_delivery_pct), 1)     AS avg_on_time,
            ROUND(AVG(k.customer_satisfaction), 2)     AS avg_csat,
            ROUND(AVG(k.attendance_pct), 1)            AS avg_attendance,
            SUM(k.bugs_resolved)                       AS total_bugs
        FROM employees e
        JOIN departments d ON d.id = e.department_id
        JOIN kpi_records k ON k.employee_id = e.id
        WHERE e.is_active = 1
        GROUP BY e.id
        ORDER BY avg_csat DESC, avg_on_time DESC
        LIMIT ?
    """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def query_department_monthly(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT
            d.name AS department,
            k.period,
            ROUND(AVG(k.tasks_completed), 1)        AS avg_tasks,
            ROUND(AVG(k.on_time_delivery_pct), 1)   AS avg_on_time,
            ROUND(AVG(k.customer_satisfaction), 2)   AS avg_csat
        FROM departments d
        JOIN employees e ON e.department_id = d.id
        JOIN kpi_records k ON k.employee_id = e.id
        WHERE e.is_active = 1
        GROUP BY d.name, k.period
        ORDER BY d.name, k.period
    """).fetchall()
    return [dict(r) for r in rows]


def export_dashboard_data() -> dict:
    """Run all queries and return a single dict suitable for canvas embedding."""
    conn = get_connection()
    try:
        create_tables(conn)
        seed_sample_data(conn)
        return {
            "summary": query_summary_stats(conn),
            "departments": query_department_metrics(conn),
            "monthly_trends": query_monthly_trends(conn),
            "top_performers": query_top_performers(conn, limit=10),
            "dept_monthly": query_department_monthly(conn),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    data = export_dashboard_data()
    print(json.dumps(data, indent=2))
