-- Apply if the DB was created before row level security was turned on. Fresh installs get this from schema.sql.
-- On Supabase, public tables are readable through its Data API with the anon key; users holds password
-- hashes and sessions holds token hashes. RLS with no policies hides every row from those API roles.
-- server.py connects as the tables' owner, which bypasses RLS, so the app is unaffected.

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE clips ENABLE ROW LEVEL SECURITY;
ALTER TABLE solo_bests ENABLE ROW LEVEL SECURITY;
ALTER TABLE leaderboard ENABLE ROW LEVEL SECURITY;
ALTER TABLE calibrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE matches ENABLE ROW LEVEL SECURITY;
ALTER TABLE rounds ENABLE ROW LEVEL SECURITY;
