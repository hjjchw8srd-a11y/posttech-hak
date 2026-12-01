UPDATE ops.assignments SET revoked_at=COALESCE(revoked_at,'-infinity'::timestamptz) WHERE state='revoked';
DROP INDEX ops.assignment_active_idx;
DROP INDEX ops.assignment_recipient_state_idx;
ALTER TABLE ops.assignments DROP COLUMN state;
CREATE UNIQUE INDEX assignment_active_idx ON ops.assignments(assigned_to_employee_id,ops_id) WHERE revoked_at IS NULL;
DELETE FROM public.postcode_migrations WHERE version='004_assignment_history.up.sql';
