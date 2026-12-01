ALTER TABLE ops.custom_field_values ALTER COLUMN value TYPE TEXT USING value #>> '{}';
DELETE FROM public.postcode_migrations WHERE version='002_custom_values.up.sql';
