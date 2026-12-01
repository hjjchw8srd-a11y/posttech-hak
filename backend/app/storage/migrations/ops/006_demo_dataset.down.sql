DO $$ BEGIN
    IF EXISTS(SELECT 1 FROM ops.state_head WHERE is_demo) THEN
        RAISE EXCEPTION 'Restore a compatible pair instead of removing demo provenance';
    END IF;
END $$;
DROP TABLE ops.import_entity_mappings,ops.dataset_cost_rounding,ops.dataset_monthly_values,
    ops.dataset_branch_details,ops.dataset_metadata;
ALTER TABLE ops.state_head DROP CONSTRAINT state_head_demo_policy_check;
ALTER TABLE ops.state_head ADD CHECK(NOT is_demo);
ALTER TABLE ops.devices DROP CONSTRAINT devices_demo_policy_check;
ALTER TABLE ops.devices ADD CHECK(simulated=0);
ALTER TABLE ops.monitor_devices DROP CONSTRAINT monitor_devices_demo_policy_check;
ALTER TABLE ops.monitor_devices ADD CHECK(source='zont');
ALTER TABLE ops.service_requests DROP CONSTRAINT service_requests_demo_policy_check;
ALTER TABLE ops.service_requests ADD CHECK(NOT COALESCE((data->>'monitoring_simulated')::boolean,false));
ALTER TABLE ops.meter_readings DROP CONSTRAINT meter_readings_demo_policy_check;
ALTER TABLE ops.meter_readings ADD CHECK(source IN ('manual','import'));
DROP FUNCTION ops.demo_dataset_allowed();
DROP TABLE ops.dataset_policy;
DELETE FROM public.postcode_migrations WHERE version='006_demo_dataset.up.sql';
