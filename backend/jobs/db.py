"""SQLite job store with crash recovery on startup."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import JOBS_DB_PATH, ensure_data_dirs


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class JobDB:
    def __init__(self, db_path: Path = JOBS_DB_PATH) -> None:
        ensure_data_dirs()
        self.db_path = db_path
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c

    def _init_schema(self) -> None:
        with self._conn() as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    job_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress REAL NOT NULL DEFAULT 0.0,
                    message TEXT NOT NULL DEFAULT '',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def create_job(
        self, job_id: str, project_id: str, job_type: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._conn() as c:
            c.execute(
                """
                INSERT INTO jobs (id, project_id, job_type, status, progress, message, attempts, payload_json, created_at, updated_at)
                VALUES (?, ?, ?, 'queued', 0.0, 'Queued', 0, ?, ?, ?)
                """,
                (job_id, project_id, job_type, json.dumps(payload), now, now),
            )
        return self.get_job(job_id)  # type: ignore[return-value]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_jobs(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._conn() as c:
            if project_id:
                rows = c.execute(
                    "SELECT * FROM jobs WHERE project_id = ? ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC"
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def update_job(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        if "result" in fields:
            fields["result_json"] = json.dumps(fields.pop("result"))
        fields["updated_at"] = _utc_now()
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [job_id]
        with self._conn() as c:
            c.execute(f"UPDATE jobs SET {cols} WHERE id = ?", vals)
        return self.get_job(job_id)

    def has_running_job(
        self, project_id: str | None = None, job_type: str | None = None
    ) -> bool:
        query = "SELECT 1 FROM jobs WHERE status IN ('running', 'queued')"
        params: list[Any] = []
        if project_id:
            query += " AND project_id = ?"
            params.append(project_id)
        if job_type:
            query += " AND job_type = ?"
            params.append(job_type)
        with self._conn() as c:
            row = c.execute(query + " LIMIT 1", params).fetchone()
        return row is not None

    def delete_jobs_for_project(self, project_id: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM jobs WHERE project_id = ?", (project_id,))

    def recover_crashed_jobs(self, max_attempts: int = 2) -> list[str]:
        """On backend startup, re-queue crashed 'running' jobs if attempts < max_attempts."""
        requeued: list[str] = []
        now = _utc_now()
        with self._conn() as c:
            requeued.extend(
                r["id"] for r in c.execute("SELECT id FROM jobs WHERE status='queued'")
            )
            rows = c.execute(
                "SELECT id, attempts FROM jobs WHERE status = 'running'"
            ).fetchall()
            for r in rows:
                if r["attempts"] < max_attempts:
                    c.execute(
                        "UPDATE jobs SET status = 'queued', message = 'Re-queued after crash', updated_at = ? WHERE id = ?",
                        (now, r["id"]),
                    )
                    requeued.append(r["id"])
                else:
                    c.execute(
                        "UPDATE jobs SET status = 'failed', error = 'Exceeded max retry attempts after crash', updated_at = ? WHERE id = ?",
                        (now, r["id"]),
                    )
        return requeued

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "job_type": row["job_type"],
            "status": row["status"],
            "progress": row["progress"],
            "message": row["message"],
            "attempts": row["attempts"],
            "payload": json.loads(row["payload_json"] or "{}"),
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "error": row["error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
