-- Apply if the DB was created before clip labels. Fresh installs get this from schema.sql.
ALTER TABLE clips ADD COLUMN IF NOT EXISTS label text CHECK (label IN ('bark', 'not_bark', 'unusable'));
