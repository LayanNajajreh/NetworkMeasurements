PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS test_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL, ended_at TEXT,
  server_ip TEXT NOT NULL, server_port INTEGER NOT NULL,
  mode TEXT NOT NULL CHECK (mode IN ('latency','throughput','custom')),
  duration_s INTEGER NOT NULL, packet_size INTEGER NOT NULL, rate_pps INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('running','completed','stopped','failed')),
  note TEXT,
  packets_sent INTEGER DEFAULT 0, packets_received INTEGER DEFAULT 0,
  server_received INTEGER, duplicates INTEGER DEFAULT 0, out_of_order INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES test_sessions(id) ON DELETE CASCADE,
  t_s INTEGER NOT NULL, sent INTEGER, received INTEGER, lost INTEGER, bytes_rx INTEGER,
  throughput_kbps REAL, rtt_avg_ms REAL, jitter_ms REAL, pps_tx REAL, pps_rx REAL,
  UNIQUE (session_id, t_s)
);

CREATE TABLE IF NOT EXISTS packets (
  session_id INTEGER NOT NULL REFERENCES test_sessions(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL, send_us INTEGER NOT NULL, recv_us INTEGER, rtt_us INTEGER,
  status TEXT NOT NULL CHECK (status IN ('ok','ooo','lost')),
  PRIMARY KEY (session_id, seq)
);

CREATE TABLE IF NOT EXISTS statistics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES test_sessions(id) ON DELETE CASCADE,
  metric TEXT NOT NULL, n INTEGER NOT NULL,
  min REAL, max REAL, mean REAL, median REAL, stddev REAL, p95 REAL,
  UNIQUE (session_id, metric)
);
