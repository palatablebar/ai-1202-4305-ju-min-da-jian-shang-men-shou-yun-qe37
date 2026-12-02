BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS freight_inbox (
    batch TEXT PRIMARY KEY,
    stamp TEXT NOT NULL,
    envelope TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS serving_editions (
    sequence INTEGER PRIMARY KEY,
    parent INTEGER NOT NULL,
    stamp TEXT NOT NULL,
    payload TEXT NOT NULL,
    source TEXT NOT NULL,
    written_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS serving_head (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    active INTEGER NOT NULL
);
INSERT OR IGNORE INTO serving_head(singleton, active) VALUES (1, 0);
CREATE TABLE IF NOT EXISTS service_events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    target TEXT NOT NULL,
    revision INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    observed_at INTEGER NOT NULL,
    report TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS service_events_target
    ON service_events(target, event_type, observed_at, revision);
CREATE TABLE IF NOT EXISTS served_requests (
    owner TEXT NOT NULL,
    request_id TEXT NOT NULL,
    input_stamp TEXT NOT NULL,
    edition INTEGER NOT NULL,
    signal_head INTEGER NOT NULL,
    question TEXT NOT NULL,
    response TEXT NOT NULL,
    PRIMARY KEY(owner, request_id)
);
PRAGMA user_version=1;
COMMIT;
