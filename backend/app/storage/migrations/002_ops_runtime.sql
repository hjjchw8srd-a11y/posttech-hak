CREATE TABLE IF NOT EXISTS ops_metadata.snapshot_head (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    revision bigint NOT NULL CHECK (revision >= 0),
    overlay_sha256 text NOT NULL CHECK (overlay_sha256 ~ '^[0-9a-f]{64}$'),
    metadata_sha256 text NOT NULL CHECK (metadata_sha256 ~ '^[0-9a-f]{64}$'),
    protected_records jsonb NOT NULL CHECK (jsonb_typeof(protected_records) = 'object')
);
