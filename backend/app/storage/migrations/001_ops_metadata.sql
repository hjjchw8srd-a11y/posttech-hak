CREATE SCHEMA IF NOT EXISTS ops_metadata;

CREATE TABLE IF NOT EXISTS ops_metadata.import_source (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    source_revision bigint NOT NULL CHECK (source_revision >= 0),
    source_digest text NOT NULL CHECK (source_digest ~ '^[0-9a-f]{64}$'),
    imported_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops_metadata.users (
    id uuid PRIMARY KEY,
    record jsonb NOT NULL CHECK (jsonb_typeof(record) = 'object')
);

CREATE TABLE IF NOT EXISTS ops_metadata.branches (
    id uuid PRIMARY KEY,
    dataset_code text UNIQUE,
    record jsonb NOT NULL CHECK (jsonb_typeof(record) = 'object')
);

CREATE TABLE IF NOT EXISTS ops_metadata.responsibles (
    branch_id uuid NOT NULL REFERENCES ops_metadata.branches (id),
    user_id uuid NOT NULL REFERENCES ops_metadata.users (id),
    position integer NOT NULL CHECK (position >= 0),
    PRIMARY KEY (branch_id, user_id),
    UNIQUE (branch_id, position)
);

CREATE INDEX IF NOT EXISTS responsibles_user_idx ON ops_metadata.responsibles (user_id);

CREATE TABLE IF NOT EXISTS ops_metadata.photos (
    id uuid PRIMARY KEY,
    branch_id uuid NOT NULL REFERENCES ops_metadata.branches (id),
    position integer CHECK (position >= 0),
    record jsonb NOT NULL CHECK (jsonb_typeof(record) = 'object'),
    UNIQUE (branch_id, position)
);

REVOKE ALL ON SCHEMA ops_metadata FROM PUBLIC;
