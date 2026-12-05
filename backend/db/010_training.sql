-- Apply if the DB was created before likeness training. Fresh installs get this from schema.sql.

-- Likeness training (training.py). Each clip's YAMNet features, computed once per scoring-settings version.
CREATE TABLE IF NOT EXISTS clip_features (
    clip_id uuid PRIMARY KEY REFERENCES clips (id) ON DELETE CASCADE,
    version text NOT NULL,
    features bytea NOT NULL
);

-- Trained likeness models. At most one is active (training.activate keeps it that way).
CREATE TABLE IF NOT EXISTS likeness_models (
    id serial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    feature_version text NOT NULL,
    weights bytea NOT NULL,
    metrics jsonb NOT NULL,
    active boolean NOT NULL DEFAULT false
);

ALTER TABLE clip_features ENABLE ROW LEVEL SECURITY;
ALTER TABLE likeness_models ENABLE ROW LEVEL SECURITY;
