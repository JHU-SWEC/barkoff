-- Apply if the DB was created before clip reviews. Fresh installs get this from schema.sql.
ALTER TABLE clips ADD COLUMN IF NOT EXISTS manual_score real CHECK (manual_score BETWEEN 0 AND 1);
ALTER TABLE clips ADD COLUMN IF NOT EXISTS reviewed_at timestamptz;
