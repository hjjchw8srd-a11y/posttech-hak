ALTER TABLE ops.custom_field_values ALTER COLUMN value TYPE JSONB USING to_jsonb(value);
UPDATE ops.custom_field_values v SET value=to_jsonb((v.value #>> '{}')::boolean)
FROM ops.custom_field_definitions d
WHERE v.definition_id=d.id AND d.value_type='boolean' AND v.value IS NOT NULL;
