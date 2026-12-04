-- Apply if the DB was created before ranked duels were saved.
-- Fresh installs get this from schema.sql. Tied rounds are replayed, so a duel can run to 5 rounds.

ALTER TABLE rounds DROP CONSTRAINT IF EXISTS rounds_index;
ALTER TABLE rounds ADD CONSTRAINT rounds_index CHECK (round_index BETWEEN 1 AND 5);
