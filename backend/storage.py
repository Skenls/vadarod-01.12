from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS demo_sessions (
    token_hash TEXT PRIMARY KEY,
    client_id INTEGER NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_traces (
    id TEXT PRIMARY KEY,
    session TEXT NOT NULL REFERENCES demo_sessions(token_hash),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    facts TEXT NOT NULL,
    context TEXT
);
CREATE INDEX IF NOT EXISTS traces_session ON chat_traces(session, created_at);
CREATE TABLE IF NOT EXISTS payment_drafts (
    id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL REFERENCES chat_traces(id),
    session TEXT NOT NULL REFERENCES demo_sessions(token_hash),
    client_id INTEGER NOT NULL,
    snapshot TEXT NOT NULL,
    expires_at REAL NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    stage TEXT NOT NULL DEFAULT 'awaiting_confirmation',
    otp_digest TEXT,
    otp_expires_at REAL,
    otp_attempts INTEGER NOT NULL DEFAULT 0,
    otp_duplicate_document_id INTEGER,
    create_key TEXT,
    sign_key TEXT,
    assertion TEXT,
    confirmed_date TEXT,
    attributes TEXT,
    document_id INTEGER,
    execute_at REAL
);
CREATE INDEX IF NOT EXISTS payment_due ON payment_drafts(stage, execute_at);
CREATE TABLE IF NOT EXISTS forecast_plans (
    session TEXT NOT NULL REFERENCES demo_sessions(token_hash),
    account TEXT NOT NULL,
    events TEXT NOT NULL,
    PRIMARY KEY (session, account)
);
CREATE TABLE IF NOT EXISTS demo_events (
    id INTEGER PRIMARY KEY,
    trace_id TEXT NOT NULL REFERENCES chat_traces(id),
    at REAL NOT NULL,
    event TEXT NOT NULL,
    version INTEGER NOT NULL,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_trace ON demo_events(trace_id, id);
CREATE TABLE IF NOT EXISTS chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL REFERENCES demo_sessions(token_hash),
    client_id INTEGER NOT NULL,
    trace_id TEXT NOT NULL REFERENCES chat_traces(id),
    turn_number INTEGER NOT NULL,
    created_at REAL NOT NULL,
    intent TEXT,
    state TEXT NOT NULL,
    user_message TEXT NOT NULL,
    assistant_message TEXT NOT NULL,
    snapshot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_history_session ON chat_history(session, client_id, turn_number);
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


@contextmanager
def connection(path: Path, *, write=False):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()


def initialize(path: Path):
    from . import bank

    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    try:
        db.execute("PRAGMA journal_mode = WAL")
        bank.init(db)
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        if not any(row[1] == "otp_duplicate_document_id" for row in db.execute("PRAGMA table_info(payment_drafts)")):
            db.execute("ALTER TABLE payment_drafts ADD COLUMN otp_duplicate_document_id INTEGER")
        db.commit()
    finally:
        db.close()
