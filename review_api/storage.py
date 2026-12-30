"""One trusted workspace per local process. Original bytes commit with the report."""

import fcntl
import os
import re
import sqlite3
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from pydantic import Field, model_validator

from investigation.schema import Run

from .contract import Model, Text, Timestamp
from .service import Problem, now


class Filters(Model):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10000000)
    merchant: Text | None = None
    status: Literal["completed", "partial", "failed", "cancelled", "running", "queued"] | None = None
    since: date | None = None
    until: date | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.since and self.until and self.since > self.until:
            raise ValueError("Invalid date range")
        return self


class Item(Model):
    run_id: UUID
    merchant_name: Text
    status: Literal["completed", "partial", "failed", "cancelled", "running", "queued"]
    created_at: Timestamp
    updated_at: Timestamp
    mode: Literal["live", "replay"]


class History(Model):
    schema_version: Literal["2.0"] = "2.0"
    items: list[Item]
    next_offset: int | None


class Error(Model):
    error: str


class Store(Protocol):
    def reserve(self, run: Run, key: str | None): ...
    def save(self, run: Run, images: dict[str, bytes]): ...
    def get(self, rid: str) -> Run | None: ...
    def lookup(self, key: str) -> Run | None: ...
    def image(self, rid: str, eid: str) -> bytes | None: ...
    def list(self, filters: Filters) -> History: ...
    def delete(self, rid: str): ...
    def ready(self) -> bool: ...
    def close(self): ...


class SQLite:
    def __init__(self, root, workspace="local", retention_days=0):
        if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,48}", workspace) or retention_days not in range(36501):
            raise ValueError("Invalid workspace or retention")
        folder = Path(root) / workspace
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink() or folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
            raise PermissionError("Use a private, owner-only workspace")
        path = folder / "reports.sqlite3"
        if path.is_symlink():
            raise PermissionError("Expected a regular database")
        self.lock = os.open(folder / "workspace.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.close(os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600))
            self.db = sqlite3.connect(path)
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA secure_delete=ON")
            self.db.executescript("""
              CREATE TABLE IF NOT EXISTS runs(
                id TEXT PRIMARY KEY, idem TEXT UNIQUE, merchant TEXT NOT NULL,
                created TEXT NOT NULL, updated TEXT NOT NULL, state TEXT NOT NULL,
                report TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS recent ON runs(created DESC,id DESC);
              CREATE TABLE IF NOT EXISTS originals(
                run TEXT REFERENCES runs(id) ON DELETE CASCADE,
                digest TEXT, data BLOB NOT NULL, PRIMARY KEY(run,digest));
            """)
            with self.db:
                for (data,) in self.db.execute(
                    "SELECT report FROM runs WHERE state IN ('queued','running')"
                ).fetchall():
                    run = Run.model_validate_json(data)
                    run.status = "failed"
                    run.updated_at = now()
                    run.error = "interrupted"
                    for part in run.progress.values():
                        if part.state in ("queued", "running"):
                            part.state = "failed"
                    self._update(run)
                # Explicit opt-in. Zero keeps everything, including legacy reports.
                if retention_days:
                    self.db.execute(
                        "DELETE FROM runs WHERE updated < ?",
                        ((now() - timedelta(days=retention_days)).isoformat(),),
                    )
        except BaseException:
            self.close()
            raise

    def ready(self):
        try:
            return self.db.execute("SELECT 1 FROM runs LIMIT 1").fetchone() in (None, (1,))
        except sqlite3.Error:
            return False

    def close(self):
        if self.lock is not None:
            if hasattr(self, "db"):
                self.db.close()
            os.close(self.lock)
            self.lock = None

    def reserve(self, run, key):
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES(?,?,?,?,?,?,?)",
                (
                    str(run.run_id),
                    sha256(key.encode()).hexdigest() if key else None,
                    run.request.merchant_name.casefold(),
                    run.created_at.isoformat(),
                    run.updated_at.isoformat(),
                    run.status,
                    run.model_dump_json(),
                ),
            )

    def _update(self, run):
        changed = self.db.execute(
            "UPDATE runs SET updated=?,state=?,report=? WHERE id=? AND state IN ('queued','running')",
            (run.updated_at.isoformat(), run.status, run.model_dump_json(), str(run.run_id)),
        )
        if changed.rowcount != 1:
            raise ValueError("Missing or finalized investigation")

    def save(self, run, images):
        Run.model_validate_json(run.model_dump_json())
        proofs = run.result.evidence if run.result else {}
        if images.keys() != proofs.keys():
            raise ValueError("Incomplete evidence")
        with self.db:
            self._update(run)
            for key, item in proofs.items():
                if sha256(images[key]).hexdigest() != item.sha256:
                    raise ValueError("Corrupt evidence")
                self.db.execute(
                    "INSERT OR IGNORE INTO originals VALUES(?,?,?)",
                    (str(run.run_id), item.sha256, images[key]),
                )

    def get(self, rid):
        row = self.db.execute("SELECT report FROM runs WHERE id=?", (rid,)).fetchone()
        return Run.model_validate_json(row[0]) if row else None

    def lookup(self, key):
        row = self.db.execute(
            "SELECT id FROM runs WHERE idem=?", (sha256(key.encode()).hexdigest(),)
        ).fetchone()
        return self.get(row[0]) if row else None

    def image(self, rid, eid):
        run = self.get(rid)
        item = run.result.evidence.get(eid) if run and run.result else None
        if item:
            row = self.db.execute(
                "SELECT data FROM originals WHERE run=? AND digest=?", (rid, item.sha256)
            ).fetchone()
            if row and sha256(row[0]).hexdigest() == item.sha256:
                return row[0]
        return None

    def list(self, filters):
        where, args = [], []
        for clause, value in [
            ("instr(merchant,?)>0", filters.merchant.casefold() if filters.merchant else None),
            ("state=?", filters.status),
            ("substr(created,1,10)>=?", filters.since),
            ("substr(created,1,10)<=?", filters.until),
        ]:
            if value is not None:
                where.append(clause)
                args.append(str(value))
        sql = """SELECT id,json_extract(report,'$.request.merchant_name'),state,created,updated,
                  json_extract(report,'$.request.mode') FROM runs WHERE """
        rows = self.db.execute(
            sql + (" AND ".join(where) or "1") + " ORDER BY created DESC,id DESC LIMIT ? OFFSET ?",
            [*args, filters.limit + 1, filters.offset],
        ).fetchall()
        items = [
            Item(run_id=i, merchant_name=n, status=s, created_at=c, updated_at=u, mode=m)
            for i, n, s, c, u, m in rows[: filters.limit]
        ]
        return History(
            items=items, next_offset=filters.offset + filters.limit if len(rows) > filters.limit else None
        )

    def delete(self, rid):
        with self.db:
            if not self.db.execute(
                "DELETE FROM runs WHERE id=? AND state NOT IN ('queued','running')", (rid,)
            ).rowcount:
                raise Problem(
                    409 if self.get(rid) else 404, "run_pending" if self.get(rid) else "run_not_found"
                )
