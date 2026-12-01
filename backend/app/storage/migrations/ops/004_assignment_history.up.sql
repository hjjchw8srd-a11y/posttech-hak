ALTER TABLE ops.assignments ADD COLUMN state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','revoked'));
UPDATE ops.assignments SET state='revoked' WHERE revoked_at IS NOT NULL;
DROP INDEX ops.assignment_active_idx;
CREATE UNIQUE INDEX assignment_active_idx ON ops.assignments(assigned_to_employee_id,ops_id) WHERE state='active';
CREATE INDEX assignment_recipient_state_idx ON ops.assignments(assigned_to_employee_id,state);
