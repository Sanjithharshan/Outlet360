-- Outlet360 SQLite Schema for operational visit and follow-up data

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS visits (
    visit_id       TEXT PRIMARY KEY,
    bdm_code       TEXT NOT NULL,
    outlet_code    TEXT NOT NULL,
    visit_date     TEXT NOT NULL,   -- ISO YYYY-MM-DD
    check_in_time  TEXT,            -- HH:MM
    started_at     TEXT NOT NULL,   -- ISO 8601 timestamp
    completed_at   TEXT,            -- ISO 8601 timestamp
    duration_mins  INTEGER,
    status         TEXT NOT NULL DEFAULT 'IN_PROGRESS', -- 'IN_PROGRESS' | 'COMPLETED' | 'ABANDONED'
    purpose        TEXT,
    checklist_json TEXT,            -- JSON object of checklist responses
    outcome        TEXT,            -- Business outcome summary
    outcome_json   TEXT,            -- Structured outcome details (JSON)
    remarks        TEXT,
    checkin_lat    REAL,
    checkin_lon    REAL,
    gps_accuracy_m REAL,
    distance_m     REAL,
    location_status TEXT NOT NULL DEFAULT 'unavailable', -- 'captured' | 'denied' | 'unavailable'
    created_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_visits_bdm_date
    ON visits (bdm_code, visit_date);

CREATE INDEX IF NOT EXISTS idx_visits_outlet_date
    ON visits (outlet_code, visit_date);

CREATE UNIQUE INDEX IF NOT EXISTS idx_visits_one_active_per_bdm_outlet
    ON visits (bdm_code, outlet_code)
    WHERE status = 'IN_PROGRESS';

CREATE TABLE IF NOT EXISTS follow_ups (
    followup_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    visit_id       TEXT REFERENCES visits(visit_id),
    outlet_code    TEXT NOT NULL,
    bdm_code       TEXT NOT NULL,
    due_date       TEXT NOT NULL,   -- ISO YYYY-MM-DD
    action_item    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'open', -- 'open' | 'completed' | 'cancelled'
    created_at     TEXT NOT NULL,
    completed_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_followups_bdm_status
    ON follow_ups (bdm_code, status, due_date);
