-- Vital Monitor Database Schema
-- Creates the main table for storing vital signs data

CREATE TABLE IF NOT EXISTS vitals_raw (
  id BIGSERIAL PRIMARY KEY,
  ts TIMESTAMPTZ NOT NULL,                 -- Measurement timestamp
  device_id TEXT NOT NULL,                 -- Device identifier (fixed for single device)
  b SMALLINT,                              -- BrPM: Breathing rate (0-60)
  m SMALLINT,                              -- Motion: Movement level (0-100)
  q SMALLINT                               -- Quality: Signal quality (0-100)
);

-- Index for efficient time-series queries
CREATE INDEX IF NOT EXISTS idx_vitals_ts ON vitals_raw (device_id, ts DESC);

-- Grant necessary permissions to the vitals user
GRANT ALL PRIVILEGES ON TABLE vitals_raw TO vitals;
GRANT USAGE, SELECT ON SEQUENCE vitals_raw_id_seq TO vitals;