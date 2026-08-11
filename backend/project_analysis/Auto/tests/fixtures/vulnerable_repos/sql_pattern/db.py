"""Database module with intentional SQL injection for E2E tests."""

import sqlite3


def get_user(user_id: str) -> dict:
    conn = sqlite3.connect("app.db")
    cursor = conn.cursor()
    # Intentional vulnerability: f-string SQL injection
    query = f"SELECT * FROM users WHERE id = {user_id}"
    cursor.execute(query)
    return cursor.fetchone()


def search_products(keyword: str) -> list:
    conn = sqlite3.connect("app.db")
    cursor = conn.cursor()
    # Another SQL injection
    cursor.execute(f"SELECT * FROM products WHERE name LIKE '%{keyword}%'")
    return cursor.fetchall()
