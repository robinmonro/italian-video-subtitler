"""Housekeeping: purge expired projects, remove orphan dirs, watch disk, weekly VACUUM.

``Janitor`` runs ``run_once`` at startup and then hourly in a daemon thread (FastAPI lifespan).
Cost rows survive purges with ``project_id`` set to NULL (ON DELETE SET NULL).
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from app import db
from app.config import Settings

log = logging.getLogger("app.janitor")

VACUUM_EVERY_S = 7 * 24 * 3600
VACUUM_KEY = "janitor.last_vacuum"
ORPHAN_MIN_AGE_S = 600  # don't race a project whose dir exists a moment before its row commits
MB = 1024 * 1024


def _remove(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path, ignore_errors=True)


def purge_expired(now: float | None = None) -> list[str]:
    """Delete projects with ``expires_at <= now``: rows (children cascade) then files."""
    now = time.time() if now is None else now
    ids = [
        r["id"]
        for r in db.connect().execute("SELECT id FROM projects WHERE expires_at <= ?", (now,))
    ]
    for pid in ids:
        with db.tx() as conn:
            conn.execute("DELETE FROM projects WHERE id = ?", (pid,))
        try:
            _remove(db.project_dir(pid))
        except ValueError:
            log.warning("purge: skipped files for invalid project id")
    if ids:
        log.info("purged %d expired project(s)", len(ids))
    return ids


def remove_orphans(min_age_s: float = ORPHAN_MIN_AGE_S, now: float | None = None) -> list[str]:
    """Delete entries under ``p/`` with no project row (older than ``min_age_s``)."""
    now = time.time() if now is None else now
    root = db.projects_root()
    if not root.is_dir():
        return []
    known = {r["id"] for r in db.connect().execute("SELECT id FROM projects")}
    removed = []
    for entry in root.iterdir():
        if entry.name in known and db.is_valid_id(entry.name):
            continue
        try:
            age = now - entry.lstat().st_mtime
        except FileNotFoundError:
            continue
        if age < min_age_s:
            continue
        _remove(entry)
        removed.append(entry.name)
    if removed:
        log.info("removed %d orphan(s) under p/", len(removed))
    return removed


@dataclass(frozen=True)
class DiskStatus:
    used_bytes: int
    free_bytes: int
    warn: bool


def _tree_size(root: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            try:
                total += os.lstat(os.path.join(dirpath, name)).st_size
            except OSError:
                pass
    return total


def disk_status(warn_used_mb: int = 4096, warn_free_mb: int = 1024) -> DiskStatus:
    """Bytes used by DATA_DIR, free bytes on its volume; warn above/below the thresholds."""
    root = db.data_dir()
    used = _tree_size(root)
    free = shutil.disk_usage(root).free
    warn = used > warn_used_mb * MB or free < warn_free_mb * MB
    return DiskStatus(used_bytes=used, free_bytes=free, warn=warn)


def maybe_vacuum(now: float | None = None) -> bool:
    """VACUUM if the last one was over a week ago (first run just records the time)."""
    now = time.time() if now is None else now
    conn = db.connect()
    row = conn.execute("SELECT value FROM kv WHERE key = ?", (VACUUM_KEY,)).fetchone()
    last = float(row["value"]) if row else None
    due = last is not None and now - last >= VACUUM_EVERY_S
    if due:
        conn.execute("VACUUM")
    if due or last is None:
        with db.tx() as c:
            c.execute(
                "INSERT INTO kv(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (VACUUM_KEY, repr(now), now),
            )
    return due


class Janitor:
    """Background thread: ``run_once`` now, then every ``settings.janitor_interval_s``."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.disk: DiskStatus | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self, now: float | None = None) -> None:
        s = self.settings
        steps = (
            ("purge", lambda: purge_expired(now)),
            ("orphans", lambda: remove_orphans(now=now)),
            ("vacuum", lambda: maybe_vacuum(now)),
            ("disk", self._check_disk),
        )
        for name, step in steps:
            try:
                step()
            except Exception:
                log.exception("janitor step %s failed", name)
        if self.disk and self.disk.warn:
            log.warning(
                "disk: %d MB used, %d MB free (warn above %d MB used / below %d MB free)",
                self.disk.used_bytes // MB,
                self.disk.free_bytes // MB,
                s.disk_warn_used_mb,
                s.disk_warn_free_mb,
            )

    def _check_disk(self) -> None:
        self.disk = disk_status(self.settings.disk_warn_used_mb, self.settings.disk_warn_free_mb)

    def _loop(self) -> None:
        try:
            while not self._stop.is_set():
                self.run_once()
                self._stop.wait(self.settings.janitor_interval_s)
        finally:
            db.close()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="janitor", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
