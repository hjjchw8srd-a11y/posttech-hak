ALTER TABLE auth.credential_versions DROP COLUMN login;
DELETE FROM public.postcode_migrations WHERE version='002_versioned_login.up.sql';
