"""Transactional experiment lifecycle and idempotency; no engine work in this DB."""

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .sql_profile import validate_request


def now():
    return datetime.now(timezone.utc).isoformat()


def compact(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


class Conflict(ValueError):
    pass


class Capacity(ValueError):
    pass


class Store:
    def __init__(self, directory, source_hash):
        self.path = Path(directory) / "experiments.sqlite"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.source_hash = source_hash
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS experiments(
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE, request_key TEXT NOT NULL UNIQUE,
                    fingerprint TEXT NOT NULL, request TEXT NOT NULL, source_hash TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled','interrupted')),
                    created TEXT NOT NULL, started TEXT, finished TEXT, result TEXT, error TEXT);
                CREATE TABLE IF NOT EXISTS events(
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    experiment_id TEXT NOT NULL REFERENCES experiments(id),
                    at TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL);
            """)
            db.execute(
                "INSERT OR IGNORE INTO metadata VALUES('workspace',?)",
                (str(uuid.uuid4()),),
            )
            db.execute(
                "INSERT OR IGNORE INTO metadata VALUES('source',?)", (source_hash,)
            )
            if (
                db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[
                    0
                ]
                != source_hash
            ):
                raise ValueError(
                    "Catalog belongs to different source bytes; use a new workspace"
                )
            self.workspace_id = db.execute(
                "SELECT value FROM metadata WHERE key='workspace'"
            ).fetchone()[0]

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    @staticmethod
    def event(db, job_id, status, detail):
        db.execute(
            "INSERT INTO events(experiment_id,at,status,detail) VALUES(?,?,?,?)",
            (job_id, now(), status, detail),
        )

    def enqueue(self, data):
        request = validate_request(data)
        encoded = compact(request)
        fingerprint = hashlib.sha256(
            (self.source_hash + "\n" + encoded).encode()
        ).hexdigest()
        with self.connection(True) as db:
            previous = db.execute(
                "SELECT id,fingerprint FROM experiments WHERE request_key=?",
                (request["request_key"],),
            ).fetchone()
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise Conflict(
                        "Request key was already used with different experiment inputs"
                    )
                return previous["id"], True
            if (
                db.execute(
                    "SELECT COUNT(*) FROM experiments WHERE status IN ('queued','running')"
                ).fetchone()[0]
                >= 8
            ):
                raise Capacity("At most eight experiments may be queued/running")
            if db.execute("SELECT COUNT(*) FROM experiments").fetchone()[0] >= 500:
                raise Capacity(
                    "This catalog holds 500 experiments; choose a new workspace"
                )
            job_id = str(uuid.uuid4())
            db.execute(
                "INSERT INTO experiments(id,request_key,fingerprint,request,source_hash,status,created) VALUES(?,?,?,?,?,'queued',?)",
                (
                    job_id,
                    request["request_key"],
                    fingerprint,
                    encoded,
                    self.source_hash,
                    now(),
                ),
            )
            self.event(
                db,
                job_id,
                "queued",
                "Accepted with immutable source and request fingerprint",
            )
            return job_id, False

    def claim(self):
        with self.connection(True) as db:
            row = db.execute(
                "SELECT id,sequence,request FROM experiments WHERE status='queued' ORDER BY sequence LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE experiments SET status='running',started=? WHERE id=?",
                (now(), row["id"]),
            )
            self.event(
                db,
                row["id"],
                "running",
                "Owned isolated worker started; variant order rotates by catalog sequence",
            )
            return {
                "id": row["id"],
                "sequence": row["sequence"],
                "request": json.loads(row["request"]),
            }

    def finish(self, job_id, status, result=None, error=None):
        if status not in {"completed", "failed", "interrupted"}:
            raise ValueError("Invalid worker terminal state")
        with self.connection(True) as db:
            changed = db.execute(
                "UPDATE experiments SET status=?,finished=?,result=?,error=? WHERE id=? AND status='running'",
                (
                    status,
                    now(),
                    compact(result) if result is not None else None,
                    error,
                    job_id,
                ),
            ).rowcount
            if changed:
                self.event(
                    db,
                    job_id,
                    status,
                    error or "Complete worker artifact published atomically",
                )
            return bool(changed)

    def cancel(self, job_id):
        with self.connection(True) as db:
            if (
                db.execute("SELECT 1 FROM experiments WHERE id=?", (job_id,)).fetchone()
                is None
            ):
                raise KeyError(job_id)
            changed = db.execute(
                "UPDATE experiments SET status='cancelled',finished=?,error='Cancellation requested; worker result cannot publish' WHERE id=? AND status IN ('queued','running')",
                (now(), job_id),
            ).rowcount
            if changed:
                self.event(
                    db,
                    job_id,
                    "cancelled",
                    "Publication fenced immediately; manager stops the owned worker",
                )
            return bool(changed)

    def recover(self):
        with self.connection(True) as db:
            rows = db.execute(
                "SELECT id FROM experiments WHERE status='running'"
            ).fetchall()
            for row in rows:
                db.execute(
                    "UPDATE experiments SET status='interrupted',finished=?,error='Previous process ended before result publication; measurements were not resumed' WHERE id=?",
                    (now(), row["id"]),
                )
                self.event(
                    db,
                    row["id"],
                    "interrupted",
                    "Recovered catalog; incomplete benchmark was not replayed",
                )
            return len(rows)

    def detail(self, job_id):
        with self.connection() as db:
            row = db.execute(
                "SELECT * FROM experiments WHERE id=?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(job_id)
            value = dict(row)
            value["request"] = json.loads(value["request"])
            value["result"] = json.loads(value["result"]) if value["result"] else None
            value["events"] = [
                dict(event)
                for event in db.execute(
                    "SELECT at,status,detail FROM events WHERE experiment_id=? ORDER BY sequence",
                    (job_id,),
                )
            ]
            return value

    def list(self):
        with self.connection() as db:
            rows = db.execute(
                "SELECT id,sequence,request,status,created,started,finished,error FROM experiments ORDER BY sequence DESC LIMIT 500"
            ).fetchall()
            return [
                {**dict(row), "request": json.loads(row["request"])} for row in rows
            ]
