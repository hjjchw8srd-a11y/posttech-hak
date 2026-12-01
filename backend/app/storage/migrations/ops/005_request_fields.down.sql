ALTER TABLE ops.meter_readings DROP CONSTRAINT meter_readings_source_check;
ALTER TABLE ops.service_requests DROP COLUMN task_id,DROP COLUMN priority,DROP COLUMN due_at,
    DROP COLUMN quote_amount_rub,DROP COLUMN actual_cost_rub;
DELETE FROM public.postcode_migrations WHERE version='005_request_fields.up.sql';
