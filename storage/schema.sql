-- SQLite schema for the grocery price comparison bot.
-- See spec §7.9.

CREATE TABLE IF NOT EXISTS config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS discovery_cache (
    item_signature TEXT NOT NULL,
    platform       TEXT NOT NULL,
    urls_json      TEXT NOT NULL,
    fetched_at     TIMESTAMP NOT NULL,
    PRIMARY KEY (item_signature, platform)
);

CREATE TABLE IF NOT EXISTS query_log (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                 TIMESTAMP NOT NULL,
    raw_message        TEXT NOT NULL,
    parsed_items_json  TEXT,
    result_json        TEXT
);

CREATE INDEX IF NOT EXISTS idx_query_log_ts ON query_log(ts);
