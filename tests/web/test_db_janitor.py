"""B3: db migrations, ids, project paths, janitor purge/orphans/disk/vacuum, lifespan wiring."""

import re
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from app import db, janitor
from app.config import load_settings
from app.main import create_app

NOW = 1_800_000_000.0


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    db.init(d)
    yield d.resolve()
    db.close()


def add_project(expires_at, owner="anna"):
    pid = db.new_id()
    with db.tx() as c:
        c.execute(
            "INSERT INTO projects(id, owner, created_at, expires_at) VALUES (?,?,?,?)",
            (pid, owner, expires_at - 86400, expires_at),
        )
        c.execute(
            "INSERT INTO captions(project_id, doc, auto_doc, updated_at) VALUES (?,?,?,?)",
            (pid, "{}", "{}", NOW),
        )
        c.execute("INSERT INTO jobs(project_id, kind) VALUES (?, 'ingest')", (pid,))
        c.execute(
            "INSERT INTO uploads(id, project_id, size, chunk_size, n_chunks, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (db.new_id(), pid, 10, 10, 1, NOW),
        )
        c.execute(
            "INSERT INTO renders(id, project_id, settings_hash, doc_version) VALUES (?,?,?,1)",
            (db.new_id(), pid, "h"),
        )
        c.execute(
            "INSERT INTO cost_events(ts, owner, project_id, provider, units, usd) "
            "VALUES (?,?,?,?,?,?)",
            (NOW, owner, pid, "assemblyai", 60, 0.01),
        )
    d = db.project_dir(pid)
    d.mkdir()
    (d / "source.mp4").write_bytes(b"x" * 100)
    return pid


def count(table, pid):
    return db.connect().execute(
        f"SELECT COUNT(*) FROM {table} WHERE project_id = ?", (pid,)
    ).fetchone()[0]


def test_migrations_idempotent(data):
    conn = db.connect()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert db.migrate(conn) == len(db.MIGRATIONS)
    db.init(data)  # re-init is a no-op
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"projects", "uploads", "jobs", "captions", "renders", "cost_events", "kv"} <= tables
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] > 0


def test_new_id_format():
    ids = {db.new_id() for _ in range(200)}
    assert len(ids) == 200
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{22}", i) for i in ids)


@pytest.mark.parametrize(
    "bad", ["../x", "..", "", "a" * 21, "a" * 23, "a" * 21 + "/", "a" * 21 + ".", "a" * 22 + "\n"]
)
def test_project_dir_rejects_bad_ids(data, bad):
    with pytest.raises(ValueError):
        db.project_dir(bad)


def test_project_dir_under_p(data):
    pid = db.new_id()
    assert db.project_dir(pid) == data / "p" / pid


def test_tx_rolls_back(data):
    with pytest.raises(RuntimeError), db.tx() as c:
        c.execute("INSERT INTO kv(key, value) VALUES ('a', '1')")
        raise RuntimeError
    assert db.connect().execute("SELECT COUNT(*) FROM kv").fetchone()[0] == 0


def test_tx_nested_savepoint(data):
    with db.tx() as c:
        c.execute("INSERT INTO kv(key, value) VALUES ('outer', '1')")
        with pytest.raises(RuntimeError), db.tx() as c2:
            c2.execute("INSERT INTO kv(key, value) VALUES ('inner', '1')")
            raise RuntimeError
    keys = [r[0] for r in db.connect().execute("SELECT key FROM kv")]
    assert keys == ["outer"]


def test_foreign_keys_enforced(data):
    with pytest.raises(sqlite3.IntegrityError), db.tx() as c:
        c.execute("INSERT INTO jobs(project_id, kind) VALUES ('nope', 'ingest')")


def test_purge_expired_keeps_cost_rows(data):
    old = add_project(expires_at=NOW - 1)
    live = add_project(expires_at=NOW + 3600)

    assert janitor.purge_expired(NOW) == [old]

    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM projects WHERE id = ?", (old,)).fetchone()[0] == 0
    for table in ("captions", "jobs", "uploads", "renders"):
        assert count(table, old) == 0
        assert count(table, live) == 1
    assert not (data / "p" / old).exists()
    costs = conn.execute("SELECT project_id, usd FROM cost_events ORDER BY id").fetchall()
    assert [(r["project_id"], r["usd"]) for r in costs] == [(None, 0.01), (live, 0.01)]

    # Non-expired project untouched.
    assert (data / "p" / live / "source.mp4").read_bytes() == b"x" * 100
    assert count("cost_events", live) == 1


def test_remove_orphans(data):
    live = add_project(expires_at=NOW + 3600)
    orphan = data / "p" / db.new_id()
    orphan.mkdir()
    (orphan / "f").write_text("x")
    junk = data / "p" / "not-an-id"
    junk.write_text("x")

    removed = janitor.remove_orphans(min_age_s=0)

    assert sorted(removed) == sorted([orphan.name, junk.name])
    assert not orphan.exists() and not junk.exists()
    assert (data / "p" / live).is_dir()


def test_remove_orphans_spares_fresh_dirs(data):
    fresh = data / "p" / db.new_id()
    fresh.mkdir()
    assert janitor.remove_orphans() == []
    assert fresh.is_dir()


def test_disk_status(data):
    (data / "blob").write_bytes(b"x" * 2048)
    st = janitor.disk_status(warn_used_mb=4096, warn_free_mb=0)
    assert st.used_bytes >= 2048 and st.free_bytes > 0 and not st.warn
    assert janitor.disk_status(warn_used_mb=4096, warn_free_mb=10**12).warn


def test_vacuum_weekly(data):
    assert janitor.maybe_vacuum(NOW) is False  # first run records the time
    assert janitor.maybe_vacuum(NOW + 3600) is False
    assert janitor.maybe_vacuum(NOW + janitor.VACUUM_EVERY_S) is True
    assert janitor.maybe_vacuum(NOW + janitor.VACUUM_EVERY_S + 1) is False


def test_lifespan_inits_db_and_runs_janitor(tmp_path):
    env = {"DATA_DIR": str(tmp_path / "data"), "WEB_DIST": str(tmp_path / "nodist")}
    app = create_app(load_settings(env))
    with TestClient(app):
        assert (tmp_path / "data" / "app.db").is_file()
        jan = app.state.janitor
        deadline = time.time() + 5
        while jan.disk is None and time.time() < deadline:
            time.sleep(0.02)
        assert jan.disk is not None
    assert jan._thread is None
