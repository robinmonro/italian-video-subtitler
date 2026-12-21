"""SQLite storage: schema migrations, per-thread connections, transactions, ids, project paths.

``init(data_dir)`` once at startup (FastAPI lifespan), then ``connect()`` / ``tx()`` from any thread.
Each thread gets its own connection (sqlite3 connections are not shared across threads); WAL lets
the request thread read while a background thread writes. Times are Unix epoch seconds (REAL).
"""

from __future__ import annotations

import base64
import re
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

DB_NAME = "app.db"
PROJECTS_SUBDIR = "p"
BUSY_TIMEOUT_MS = 5000
ID_RE = re.compile(r"[A-Za-z0-9_-]{22}")

# Append only: each entry is one schema version (PRAGMA user_version = its 1-based index).
MIGRATIONS: list[str] = [
    """
    CREATE TABLE projects (
        id          TEXT PRIMARY KEY,
        owner       TEXT NOT NULL,
        title       TEXT NOT NULL DEFAULT '',
        status      TEXT NOT NULL DEFAULT 'uploading',
        created_at  REAL NOT NULL,
        expires_at  REAL NOT NULL,
        w           INTEGER,
        h           INTEGER,
        duration    REAL,
        fps         REAL,
        hdr         INTEGER NOT NULL DEFAULT 0,
        error       TEXT
    );
    CREATE INDEX projects_owner ON projects(owner, created_at);
    CREATE INDEX projects_expires ON projects(expires_at);

    CREATE TABLE uploads (
        id          TEXT PRIMARY KEY,
        project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        size        INTEGER NOT NULL,
        chunk_size  INTEGER NOT NULL,
        n_chunks    INTEGER NOT NULL,
        received    BLOB NOT NULL DEFAULT x'',
        created_at  REAL NOT NULL
    );
    CREATE INDEX uploads_project ON uploads(project_id);

    CREATE TABLE jobs (
        id            INTEGER PRIMARY KEY,
        project_id    TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        kind          TEXT NOT NULL
                      CHECK (kind IN ('ingest','transcribe','translate','corrections','render')),
        lane          TEXT NOT NULL DEFAULT 'default',
        params        TEXT NOT NULL DEFAULT '{}',
        state         TEXT NOT NULL DEFAULT 'queued'
                      CHECK (state IN ('queued','running','done','failed','cancelled')),
        attempts      INTEGER NOT NULL DEFAULT 0,
        run_after     REAL NOT NULL DEFAULT 0,
        heartbeat_at  REAL,
        progress      REAL NOT NULL DEFAULT 0,
        error         TEXT,
        created_at    REAL NOT NULL DEFAULT ((julianday('now') - 2440587.5) * 86400.0)
    );
    CREATE INDEX jobs_state_run_after ON jobs(state, run_after);
    CREATE INDEX jobs_project ON jobs(project_id);

    CREATE TABLE captions (
        project_id  TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
        version     INTEGER NOT NULL DEFAULT 1,
        doc         TEXT NOT NULL,
        auto_doc    TEXT NOT NULL,
        updated_at  REAL NOT NULL
    );

    CREATE TABLE renders (
        id             TEXT PRIMARY KEY,
        project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        settings_hash  TEXT NOT NULL,
        doc_version    INTEGER NOT NULL,
        settings       TEXT NOT NULL DEFAULT '{}',
        state          TEXT NOT NULL DEFAULT 'queued'
                       CHECK (state IN ('queued','rendering','done','failed')),
        path           TEXT,
        bytes          INTEGER,
        error          TEXT,
        created_at     REAL NOT NULL DEFAULT ((julianday('now') - 2440587.5) * 86400.0)
    );
    CREATE INDEX renders_project_hash ON renders(project_id, settings_hash, doc_version);

    CREATE TABLE cost_events (
        id          INTEGER PRIMARY KEY,
        ts          REAL NOT NULL,
        owner       TEXT NOT NULL,
        project_id  TEXT REFERENCES projects(id) ON DELETE SET NULL,
        provider    TEXT NOT NULL,
        units       REAL NOT NULL DEFAULT 0,
        usd         REAL NOT NULL DEFAULT 0
    );
    CREATE INDEX cost_events_ts ON cost_events(ts);
    CREATE INDEX cost_events_project ON cost_events(project_id);

    CREATE TABLE kv (
        key         TEXT PRIMARY KEY,
        value       TEXT NOT NULL,
        updated_at  REAL NOT NULL DEFAULT ((julianday('now') - 2440587.5) * 86400.0)
    );
    """,
]

_state_lock = threading.Lock()
_data_dir: Path | None = None
_local = threading.local()


def init(data_dir: Path) -> None:
    """Point the module at ``data_dir`` (creating it and ``p/``) and apply pending migrations."""
    global _data_dir
    data_dir = Path(data_dir).resolve()
    (data_dir / PROJECTS_SUBDIR).mkdir(parents=True, exist_ok=True)
    with _state_lock:
        _data_dir = data_dir
        migrate(connect())


def data_dir() -> Path:
    if _data_dir is None:
        raise RuntimeError("db.init() has not been called")
    return _data_dir


def db_path() -> Path:
    return data_dir() / DB_NAME


def _open(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None, timeout=BUSY_TIMEOUT_MS / 1000)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connect() -> sqlite3.Connection:
    """This thread's connection to the current database (autocommit; use ``tx()`` to write)."""
    path = str(db_path())
    conns: dict[str, sqlite3.Connection] = getattr(_local, "conns", None) or {}
    _local.conns = conns
    conn = conns.get(path)
    if conn is None:
        conn = conns[path] = _open(Path(path))
    return conn


def close() -> None:
    """Close this thread's connections (call at thread exit / shutdown)."""
    for conn in (getattr(_local, "conns", None) or {}).values():
        conn.close()
    _local.conns = {}


def migrate(conn: sqlite3.Connection) -> int:
    """Apply migrations newer than ``PRAGMA user_version``; returns the resulting version."""
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version, sql in enumerate(MIGRATIONS[current:], start=current + 1):
        try:
            conn.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return max(current, len(MIGRATIONS))


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """Write transaction (BEGIN IMMEDIATE); nested use becomes a savepoint."""
    conn = connect()
    if conn.in_transaction:
        name = f"sp_{secrets.token_hex(4)}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield conn
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        conn.execute(f"RELEASE {name}")
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def new_id() -> str:
    """22-char URL-safe random id (128 bits)."""
    return base64.urlsafe_b64encode(secrets.token_bytes(16)).rstrip(b"=").decode("ascii")


def is_valid_id(value: str) -> bool:
    return isinstance(value, str) and ID_RE.fullmatch(value) is not None


def projects_root() -> Path:
    return data_dir() / PROJECTS_SUBDIR


def project_dir(project_id: str) -> Path:
    """``{DATA_DIR}/p/{id}`` for a valid id; raises ``ValueError`` on bad ids or traversal."""
    if not is_valid_id(project_id):
        raise ValueError("invalid project id")
    root = projects_root().resolve()
    path = (root / project_id).resolve()
    if path.parent != root:
        raise ValueError("project path escapes data dir")
    return path
