"""
SQLite persistence layer for saved analyses.

Schema is created on first connect; all operations are async via aiosqlite.
"""

from __future__ import annotations

import json
import aiosqlite
from pathlib import Path
from datetime import datetime

DB_PATH = Path(__file__).parent / "analyses.db"

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS analyses (
    analysis_id       TEXT PRIMARY KEY,
    event_type        TEXT NOT NULL,
    event_description TEXT NOT NULL,
    region            TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    verdict_passed    INTEGER NOT NULL,
    portfolio_score   REAL,
    analysis_json     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_event_type ON analyses (event_type);
CREATE INDEX IF NOT EXISTS idx_created_at ON analyses (created_at);
"""


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(CREATE_TABLE)
        await db.commit()


async def save_analysis(analysis_id: str, analysis_json: str) -> None:
    data = json.loads(analysis_json)
    event = data.get("event", {})
    portfolio_score = (
        data.get("portfolio_report", {}).get("portfolio_net_score")
        if data.get("portfolio_report")
        else None
    )
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT OR REPLACE INTO analyses
                (analysis_id, event_type, event_description, region,
                 created_at, verdict_passed, portfolio_score, analysis_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis_id,
                event.get("event_type", "other"),
                event.get("description", ""),
                event.get("region", "india"),
                data.get("created_at", datetime.utcnow().isoformat()),
                1 if data.get("verdict", {}).get("passed", False) else 0,
                portfolio_score,
                analysis_json,
            ),
        )
        await db.commit()


async def get_analysis(analysis_id: str) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT analysis_json FROM analyses WHERE analysis_id = ?",
            (analysis_id,),
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None


async def list_analyses() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT analysis_id, event_type, event_description, region,
                   created_at, verdict_passed, portfolio_score
            FROM analyses
            ORDER BY created_at DESC
            """
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        {
            "analysis_id": r[0],
            "event_type": r[1],
            "event_description": r[2],
            "region": r[3],
            "created_at": r[4],
            "verdict_passed": bool(r[5]),
            "portfolio_score": r[6],
        }
        for r in rows
    ]


async def get_two_analyses(id1: str, id2: str) -> tuple[str | None, str | None]:
    a1 = await get_analysis(id1)
    a2 = await get_analysis(id2)
    return a1, a2
