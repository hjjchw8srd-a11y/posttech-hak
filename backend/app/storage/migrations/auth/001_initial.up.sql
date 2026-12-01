CREATE SCHEMA auth;

CREATE TABLE auth.sessions (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "token_hash" TEXT NOT NULL,
    "user_id" UUID NOT NULL,
    "expires_at" TIMESTAMPTZ NOT NULL,
    "revoked_at" TIMESTAMPTZ,
    "password_verified" BOOLEAN NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);


CREATE TABLE auth.accounts (
    id UUID PRIMARY KEY, employee_id UUID NOT NULL UNIQUE,
    login TEXT NOT NULL UNIQUE CHECK(login=lower(btrim(login)) AND login ~ '^[a-z0-9][a-z0-9._-]{2,63}$')
);
CREATE TABLE auth.credential_versions (
    id UUID PRIMARY KEY, employee_id UUID NOT NULL REFERENCES auth.accounts(employee_id) ON DELETE CASCADE,
    password_hash TEXT NOT NULL CHECK(password_hash LIKE '$argon2id$%'),
    must_change_password BOOLEAN NOT NULL DEFAULT false, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX credential_employee_idx ON auth.credential_versions(employee_id);
ALTER TABLE auth.sessions ADD FOREIGN KEY(user_id) REFERENCES auth.accounts(employee_id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED;
CREATE INDEX sessions_employee_idx ON auth.sessions(user_id);
CREATE UNIQUE INDEX session_token_idx ON auth.sessions(token_hash);

