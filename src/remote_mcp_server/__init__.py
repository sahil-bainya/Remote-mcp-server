import os
import sqlite3
import tempfile
from contextlib import asynccontextmanager, closing
from datetime import date as Date
from typing import Annotated

import aiosqlite
from fastmcp import FastMCP
from pydantic import Field

DB_PATH = os.getenv(
    "EXPENSE_DB_PATH",
    os.path.join(tempfile.gettempdir(), "expenses.db"),
)
CATEGORIES_PATH = os.path.join(os.path.dirname(__file__), "categories.json")

Amount = Annotated[float, Field(gt=0, description="Amount spent, above zero")]

mcp = FastMCP("ExpenseTracker")


def init_db():
    # Runs once at import, before any event loop exists, so plain sqlite3 is fine
    with closing(sqlite3.connect(DB_PATH)) as c, c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS expenses(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            amount REAL NOT NULL,
            date TEXT NOT NULL,
            subcategory TEXT DEFAULT '',
            note TEXT DEFAULT ''
        )
        """)


init_db()


@asynccontextmanager
async def get_db():
    """Open a connection whose rows can be turned into dicts."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        yield db


@mcp.tool
async def add_expense(
    date: Date,
    amount: Amount,
    category: str,
    subcategory: str = "",
    note: str = "",
):
    """Add a new expense entry. Date format: YYYY-MM-DD."""
    async with get_db() as db:
        cur = await db.execute(
            "INSERT INTO expenses (date, amount, category, subcategory, note) "
            "VALUES (?, ?, ?, ?, ?)",
            (date.isoformat(), amount, category, subcategory, note),
        )
        await db.commit()
        return {"status": "ok", "id": cur.lastrowid}


@mcp.tool
async def list_expenses(start_date: Date, end_date: Date):
    """List all expense entries within an inclusive date range."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, date, amount, category, subcategory, note FROM expenses "
            "WHERE date BETWEEN ? AND ? ORDER BY date, id",
            (start_date.isoformat(), end_date.isoformat()),
        )
        return [dict(row) for row in await cur.fetchall()]


@mcp.tool
async def summarize(start_date: Date, end_date: Date, category: str | None = None):
    """Total spending and entry count per category within an inclusive date range."""
    query = (
        "SELECT category, SUM(amount) AS total_amount, COUNT(*) AS count "
        "FROM expenses WHERE date BETWEEN ? AND ?"
    )
    params = [start_date.isoformat(), end_date.isoformat()]

    if category:
        query += " AND category = ? COLLATE NOCASE"
        params.append(category)

    query += " GROUP BY category ORDER BY category"

    async with get_db() as db:
        cur = await db.execute(query, params)
        return [dict(row) for row in await cur.fetchall()]


@mcp.tool
async def update_expense(
    expense_id: int,
    date: Date | None = None,
    amount: Amount | None = None,
    category: str | None = None,
    subcategory: str | None = None,
    note: str | None = None,
):
    """Update an expense by id. Only the fields provided are changed."""
    changes = {
        "date": date.isoformat() if date else None,
        "amount": amount,
        "category": category,
        "subcategory": subcategory,
        "note": note,
    }
    changes = {k: v for k, v in changes.items() if v is not None}
    if not changes:
        return {"status": "error", "message": "Nothing to update"}

    # Column names come from the fixed keys above, never from user input
    columns = ", ".join(f"{k} = ?" for k in changes)

    async with get_db() as db:
        cur = await db.execute(
            f"UPDATE expenses SET {columns} WHERE id = ?",
            (*changes.values(), expense_id),
        )
        await db.commit()

    if cur.rowcount == 0:
        return {"status": "error", "message": f"No expense with id {expense_id}"}
    return {"status": "ok", "id": expense_id}


@mcp.tool
async def delete_expense(expense_id: int):
    """Delete an expense by id."""
    async with get_db() as db:
        cur = await db.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        await db.commit()

    if cur.rowcount == 0:
        return {"status": "error", "message": f"No expense with id {expense_id}"}
    return {"status": "ok", "id": expense_id}


@mcp.tool
async def categories():
    """List the allowed categories and subcategories. Check before adding."""
    with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
        return f.read()


# start the server
if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=8000)


# ?  uv run src/remote_mcp_server/__init__.py  <-- to run the server
# ? uv run fastmcp dev inspector src/remote_mcp_server/__init__.py   <-- to run the mcp inspector