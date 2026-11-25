CREATE TABLE IF NOT EXISTS sorting_policy (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    policy_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sort_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    session_id TEXT NULL REFERENCES sessions(id) ON DELETE SET NULL,
    track_id INTEGER NOT NULL,
    class_name TEXT,
    bin TEXT NOT NULL,
    confidence REAL NOT NULL,
    agreement REAL NOT NULL,
    frames_seen INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    reason TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sort_decisions_session_ts ON sort_decisions(session_id, ts);
