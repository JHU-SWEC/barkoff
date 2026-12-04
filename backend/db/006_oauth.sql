-- Apply if the DB was created before Google/Apple sign-in. Fresh installs get this from schema.sql.

ALTER TABLE users ADD COLUMN IF NOT EXISTS supabase_user_id uuid UNIQUE;
