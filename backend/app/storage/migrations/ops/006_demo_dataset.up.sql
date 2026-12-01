CREATE TABLE ops.dataset_policy (
    singleton BOOLEAN PRIMARY KEY DEFAULT true CHECK(singleton),
    allow_demo BOOLEAN NOT NULL DEFAULT false
);
INSERT INTO ops.dataset_policy DEFAULT VALUES;
CREATE FUNCTION ops.demo_dataset_allowed() RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT COALESCE((SELECT allow_demo FROM ops.dataset_policy WHERE singleton),false)
$$;
ALTER TABLE ops.state_head DROP CONSTRAINT state_head_is_demo_check;
ALTER TABLE ops.state_head ADD CONSTRAINT state_head_demo_policy_check CHECK(NOT is_demo OR ops.demo_dataset_allowed());
ALTER TABLE ops.devices DROP CONSTRAINT devices_simulated_check;
ALTER TABLE ops.devices ADD CONSTRAINT devices_demo_policy_check CHECK(simulated=0 OR (simulated=1 AND ops.demo_dataset_allowed()));
ALTER TABLE ops.monitor_devices DROP CONSTRAINT monitor_devices_source_check;
ALTER TABLE ops.monitor_devices ADD CONSTRAINT monitor_devices_demo_policy_check CHECK(source='zont' OR (source='demo' AND ops.demo_dataset_allowed()));
ALTER TABLE ops.service_requests DROP CONSTRAINT service_requests_data_check;
ALTER TABLE ops.service_requests ADD CONSTRAINT service_requests_demo_policy_check CHECK(
    NOT COALESCE((data->>'monitoring_simulated')::boolean,false) OR ops.demo_dataset_allowed()
);
ALTER TABLE ops.meter_readings DROP CONSTRAINT meter_readings_source_check;
ALTER TABLE ops.meter_readings ADD CONSTRAINT meter_readings_demo_policy_check CHECK(source IN ('manual','import') OR (source='seed' AND ops.demo_dataset_allowed()));
CREATE TABLE ops.dataset_metadata (
    singleton BOOLEAN PRIMARY KEY DEFAULT true CHECK(singleton),
    version INTEGER NOT NULL, source_sha256 TEXT NOT NULL, manifest JSONB NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE ops.dataset_branch_details (
    ops_id UUID PRIMARY KEY REFERENCES ops.branches(id),
    branch_code TEXT NOT NULL UNIQUE, is_peer BOOLEAN NOT NULL,
    passport JSONB NOT NULL, passport_history JSONB NOT NULL
);
CREATE TABLE ops.dataset_monthly_values (
    ops_id UUID NOT NULL REFERENCES ops.branches(id), month TEXT NOT NULL,
    resource TEXT NOT NULL, unit TEXT, actual NUMERIC, cost_rub NUMERIC,
    forecast NUMERIC, forecast_source TEXT,
    PRIMARY KEY(ops_id,month,resource)
);
CREATE INDEX dataset_resource_month_idx ON ops.dataset_monthly_values(resource,month);
CREATE TABLE ops.dataset_cost_rounding (
    ops_id UUID NOT NULL REFERENCES ops.branches(id),
    resource_type_id UUID NOT NULL REFERENCES ops.resource_types(id), month TEXT NOT NULL,
    quantity NUMERIC NOT NULL, rate NUMERIC NOT NULL, fee NUMERIC NOT NULL, published NUMERIC NOT NULL,
    PRIMARY KEY(ops_id,resource_type_id,month)
);
CREATE TABLE ops.import_entity_mappings (
    source_key TEXT NOT NULL, entity_type TEXT NOT NULL, source_id TEXT NOT NULL,
    target_id TEXT NOT NULL, source_ops_id UUID, target_ops_id UUID REFERENCES ops.branches(id),
    reason TEXT NOT NULL, PRIMARY KEY(source_key,entity_type,source_id)
);
