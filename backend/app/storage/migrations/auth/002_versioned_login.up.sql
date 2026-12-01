ALTER TABLE auth.credential_versions ADD COLUMN login TEXT;
UPDATE auth.credential_versions c SET login=a.login FROM auth.accounts a WHERE c.employee_id=a.employee_id;
ALTER TABLE auth.credential_versions ALTER COLUMN login SET NOT NULL;
ALTER TABLE auth.credential_versions ADD CHECK(login=lower(btrim(login)) AND login ~ '^[a-z0-9][a-z0-9._-]{2,63}$');
