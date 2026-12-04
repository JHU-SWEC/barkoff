-- Apply if the DB was created before usernames and friends. Fresh installs get this from schema.sql.

-- Usernames: existing accounts get one made from their display name plus 4 characters; they can change it on Profile.
ALTER TABLE users ADD COLUMN IF NOT EXISTS username text;
UPDATE users
SET username = coalesce(nullif(left(lower(regexp_replace(display_name, '[^a-zA-Z0-9_]', '', 'g')), 15), ''), 'player')
               || '_' || substr(md5(id::text), 1, 4)
WHERE username IS NULL;
UPDATE users SET username = 'player_' || substr(md5(id::text), 1, 8) WHERE length(username) < 7;
ALTER TABLE users ALTER COLUMN username SET NOT NULL;
-- Lets code from before this migration keep creating accounts; new code always picks one.
ALTER TABLE users ALTER COLUMN username SET DEFAULT 'player_' || substr(md5(random()::text), 1, 10);
ALTER TABLE users ADD CONSTRAINT users_username_key UNIQUE (username);
ALTER TABLE users ADD CONSTRAINT users_username_format CHECK (username ~ '^[a-z0-9_]{3,20}$');

CREATE TABLE IF NOT EXISTS friendships (
    requester_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    addressee_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'pending',
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (requester_id, addressee_id),
    CONSTRAINT friendships_status CHECK (status IN ('pending', 'accepted')),
    CONSTRAINT friendships_distinct CHECK (requester_id <> addressee_id)
);

CREATE INDEX IF NOT EXISTS friendships_addressee ON friendships (addressee_id);
ALTER TABLE friendships ENABLE ROW LEVEL SECURITY;
