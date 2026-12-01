ALTER TABLE ops.service_requests ADD COLUMN task_id UUID REFERENCES ops.maintenance_tasks(id) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE ops.service_requests ADD COLUMN priority TEXT;
ALTER TABLE ops.service_requests ADD COLUMN due_at TIMESTAMPTZ;
ALTER TABLE ops.service_requests ADD COLUMN quote_amount_rub NUMERIC;
ALTER TABLE ops.service_requests ADD COLUMN actual_cost_rub NUMERIC;
UPDATE ops.service_requests SET task_id=(data->>'task_id')::uuid,priority=data->>'priority',
    due_at=(data->>'due_at')::timestamptz,quote_amount_rub=(data->>'quote_amount_rub')::numeric,
    actual_cost_rub=(data->>'actual_cost_rub')::numeric;
CREATE INDEX request_due_idx ON ops.service_requests(branch_id,due_at);
CREATE INDEX request_task_idx ON ops.service_requests(task_id);
ALTER TABLE ops.meter_readings ADD CHECK(source IN ('manual','import'));
