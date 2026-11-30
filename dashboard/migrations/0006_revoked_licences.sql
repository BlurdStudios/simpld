CREATE TABLE IF NOT EXISTS revoked_licences (
  serial TEXT PRIMARY KEY,
  site_id TEXT NOT NULL,
  revoked_at TEXT NOT NULL,
  reason TEXT
);
