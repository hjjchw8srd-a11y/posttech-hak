CREATE SCHEMA ops;

CREATE TABLE ops.networks (
    "id" UUID PRIMARY KEY,
    "name" TEXT NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.roles (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "code" TEXT NOT NULL,
    "name" TEXT NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0,
    UNIQUE(code)
);

CREATE TABLE ops.employees (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "display_name" TEXT NOT NULL,
    "role_code" TEXT NOT NULL,
    "active" BOOLEAN NOT NULL,
    "network_id" UUID,
    _position BIGINT NOT NULL DEFAULT 0,
    auth_version UUID
);

CREATE TABLE ops.regions (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "name" TEXT NOT NULL,
    "code" TEXT NOT NULL,
    "climate_zone" TEXT NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.settlements (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "region_id" UUID NOT NULL,
    "name" TEXT NOT NULL,
    "code" TEXT NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.branch_types (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "code" TEXT NOT NULL,
    "name" TEXT NOT NULL,
    "active" BOOLEAN NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.equipment_types (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "code" TEXT NOT NULL,
    "name" TEXT NOT NULL,
    "active" BOOLEAN NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.resource_types (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "code" TEXT NOT NULL,
    "name" TEXT NOT NULL,
    "unit" TEXT NOT NULL,
    "unit_label" TEXT NOT NULL,
    "analytic_kind" TEXT NOT NULL,
    "active" BOOLEAN NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.maintenance_types (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "code" TEXT NOT NULL,
    "name" TEXT NOT NULL,
    "active" BOOLEAN NOT NULL,
    "default_interval_days" BIGINT,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.contractors (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "name" TEXT NOT NULL,
    "contact_label" TEXT,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.branches (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "postal_code" TEXT NOT NULL,
    "settlement_id" UUID NOT NULL,
    "branch_type_id" UUID NOT NULL,
    "address" TEXT NOT NULL,
    "area_m2" NUMERIC NOT NULL,
    "floors" BIGINT NOT NULL,
    "weekly_open_hours" NUMERIC NOT NULL,
    "timezone" TEXT NOT NULL,
    "schedule" JSONB NOT NULL,
    "heating_kind" TEXT NOT NULL,
    "network_id" UUID,
    "dataset_code" TEXT,
    "heated_area_m2" NUMERIC,
    "placement_type" TEXT,
    "created_by_user_id" UUID,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.equipment (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "name" TEXT NOT NULL,
    "equipment_type_id" UUID NOT NULL,
    "serial_number" TEXT,
    "installed_on" DATE,
    "energy_history" JSONB NOT NULL,
    "replaces_equipment_id" UUID,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.meters (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "resource_type_id" UUID NOT NULL,
    "serial_number" TEXT,
    "multiplier" NUMERIC NOT NULL,
    "installed_at" TIMESTAMPTZ NOT NULL,
    "retired_at" TIMESTAMPTZ,
    "initial_value" NUMERIC NOT NULL,
    "replacement_of_id" UUID,
    "equipment_id" UUID,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.meter_readings (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "meter_id" UUID NOT NULL,
    "measured_at" TIMESTAMPTZ NOT NULL,
    "value" NUMERIC NOT NULL,
    "source" TEXT NOT NULL,
    "quality" TEXT NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.tariffs (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "resource_type_id" UUID NOT NULL,
    "valid_from" TIMESTAMPTZ NOT NULL,
    "valid_to" TIMESTAMPTZ,
    "price_per_unit" NUMERIC NOT NULL,
    "currency" TEXT NOT NULL,
    "fixed_monthly_rub" NUMERIC NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.visitor_statistics (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "month" TEXT NOT NULL,
    "visitors" BIGINT NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.maintenance_tasks (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "maintenance_type_id" UUID NOT NULL,
    "title" TEXT NOT NULL,
    "assigned_user_id" UUID NOT NULL,
    "contractor_id" UUID,
    "due_at" TIMESTAMPTZ NOT NULL,
    "status" TEXT NOT NULL,
    "recurrence_days" BIGINT,
    "series_id" UUID,
    "occurrence_date" DATE NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.maintenance_logs (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "task_id" UUID NOT NULL,
    "performed_at" TIMESTAMPTZ NOT NULL,
    "author_user_id" UUID NOT NULL,
    "note" TEXT NOT NULL,
    "outcome" TEXT NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.custom_field_definitions (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "entity_type" TEXT NOT NULL,
    "key" TEXT NOT NULL,
    "label" TEXT NOT NULL,
    "value_type" TEXT NOT NULL,
    "required" BOOLEAN NOT NULL,
    "active" BOOLEAN NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.custom_field_values (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "definition_id" UUID NOT NULL,
    "entity_id" UUID NOT NULL,
    "value" TEXT,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.notifications (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "recipient_id" UUID NOT NULL,
    "task_id" UUID NOT NULL,
    "occurrence_date" DATE NOT NULL,
    "kind" TEXT NOT NULL,
    "read_at" TIMESTAMPTZ,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.audit_logs (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "actor_id" UUID NOT NULL,
    "action" TEXT NOT NULL,
    "entity_type" TEXT NOT NULL,
    "entity_id" UUID NOT NULL,
    "before" JSONB,
    "after" JSONB,
    "request_id" UUID NOT NULL,
    "timestamp" TIMESTAMPTZ NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.import_previews (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "owner_id" UUID NOT NULL,
    "scope_revision" BIGINT NOT NULL,
    "file_hash" TEXT NOT NULL,
    "normalized_rows" JSONB NOT NULL,
    "errors" JSONB NOT NULL,
    "expires_at" TIMESTAMPTZ NOT NULL,
    "state" TEXT NOT NULL,
    "result" JSONB,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.idempotency_records (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "principal_id" UUID NOT NULL,
    "route" TEXT NOT NULL,
    "key" TEXT NOT NULL,
    "request_hash" TEXT NOT NULL,
    "status_code" BIGINT NOT NULL,
    "response" JSONB NOT NULL,
    "expires_at" TIMESTAMPTZ NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.media (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "filename" TEXT NOT NULL,
    "mime" TEXT NOT NULL,
    "size" BIGINT NOT NULL,
    "sha256" TEXT NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.monthly_receipts (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "resource_type_id" UUID NOT NULL,
    "month" TEXT NOT NULL,
    "quantity" NUMERIC,
    "cost_rub" NUMERIC,
    _position BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE ops.service_requests (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "author_id" UUID NOT NULL,
    "title" TEXT NOT NULL,
    "equipment_id" UUID,
    "data" JSONB NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0,
    assigned_to_employee_id UUID,
    status TEXT,
    work_status TEXT,
    incident_id TEXT UNIQUE,
    CHECK(NOT COALESCE((data->>'monitoring_simulated')::boolean,false))
);

CREATE TABLE ops.engineering_records (
    "id" UUID PRIMARY KEY,
    "version" BIGINT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "archived_at" TIMESTAMPTZ,
    "branch_id" UUID NOT NULL,
    "author_id" UUID NOT NULL,
    "kind" TEXT NOT NULL,
    "data" JSONB NOT NULL,
    _position BIGINT NOT NULL DEFAULT 0
);

ALTER TABLE ops.employees ADD FOREIGN KEY ("network_id") REFERENCES ops.networks(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX users_network_id_idx ON ops.employees("network_id");

ALTER TABLE ops.settlements ADD FOREIGN KEY ("region_id") REFERENCES ops.regions(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX settlements_region_id_idx ON ops.settlements("region_id");

ALTER TABLE ops.branches ADD FOREIGN KEY ("settlement_id") REFERENCES ops.settlements(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX branches_settlement_id_idx ON ops.branches("settlement_id");

ALTER TABLE ops.branches ADD FOREIGN KEY ("branch_type_id") REFERENCES ops.branch_types(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX branches_branch_type_id_idx ON ops.branches("branch_type_id");

ALTER TABLE ops.branches ADD FOREIGN KEY ("network_id") REFERENCES ops.networks(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX branches_network_id_idx ON ops.branches("network_id");

ALTER TABLE ops.branches ADD FOREIGN KEY ("created_by_user_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX branches_created_by_user_id_idx ON ops.branches("created_by_user_id");

ALTER TABLE ops.equipment ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX equipment_branch_id_idx ON ops.equipment("branch_id");

ALTER TABLE ops.equipment ADD FOREIGN KEY ("equipment_type_id") REFERENCES ops.equipment_types(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX equipment_equipment_type_id_idx ON ops.equipment("equipment_type_id");

ALTER TABLE ops.equipment ADD FOREIGN KEY ("replaces_equipment_id") REFERENCES ops.equipment(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX equipment_replaces_equipment_id_idx ON ops.equipment("replaces_equipment_id");

ALTER TABLE ops.meters ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX meters_branch_id_idx ON ops.meters("branch_id");

ALTER TABLE ops.meters ADD FOREIGN KEY ("resource_type_id") REFERENCES ops.resource_types(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX meters_resource_type_id_idx ON ops.meters("resource_type_id");

ALTER TABLE ops.meters ADD FOREIGN KEY ("replacement_of_id") REFERENCES ops.meters(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX meters_replacement_of_id_idx ON ops.meters("replacement_of_id");

ALTER TABLE ops.meters ADD FOREIGN KEY ("equipment_id") REFERENCES ops.equipment(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX meters_equipment_id_idx ON ops.meters("equipment_id");

ALTER TABLE ops.meter_readings ADD FOREIGN KEY ("meter_id") REFERENCES ops.meters(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX meter_readings_meter_id_idx ON ops.meter_readings("meter_id");

ALTER TABLE ops.tariffs ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX tariffs_branch_id_idx ON ops.tariffs("branch_id");

ALTER TABLE ops.tariffs ADD FOREIGN KEY ("resource_type_id") REFERENCES ops.resource_types(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX tariffs_resource_type_id_idx ON ops.tariffs("resource_type_id");

ALTER TABLE ops.visitor_statistics ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX visitor_statistics_branch_id_idx ON ops.visitor_statistics("branch_id");

ALTER TABLE ops.maintenance_tasks ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX maintenance_tasks_branch_id_idx ON ops.maintenance_tasks("branch_id");

ALTER TABLE ops.maintenance_tasks ADD FOREIGN KEY ("maintenance_type_id") REFERENCES ops.maintenance_types(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX maintenance_tasks_maintenance_type_id_idx ON ops.maintenance_tasks("maintenance_type_id");

ALTER TABLE ops.maintenance_tasks ADD FOREIGN KEY ("assigned_user_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX maintenance_tasks_assigned_user_id_idx ON ops.maintenance_tasks("assigned_user_id");

ALTER TABLE ops.maintenance_tasks ADD FOREIGN KEY ("contractor_id") REFERENCES ops.contractors(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX maintenance_tasks_contractor_id_idx ON ops.maintenance_tasks("contractor_id");

ALTER TABLE ops.maintenance_logs ADD FOREIGN KEY ("task_id") REFERENCES ops.maintenance_tasks(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX maintenance_logs_task_id_idx ON ops.maintenance_logs("task_id");

ALTER TABLE ops.maintenance_logs ADD FOREIGN KEY ("author_user_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX maintenance_logs_author_user_id_idx ON ops.maintenance_logs("author_user_id");

ALTER TABLE ops.custom_field_values ADD FOREIGN KEY ("definition_id") REFERENCES ops.custom_field_definitions(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX custom_field_values_definition_id_idx ON ops.custom_field_values("definition_id");

ALTER TABLE ops.notifications ADD FOREIGN KEY ("recipient_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX notifications_recipient_id_idx ON ops.notifications("recipient_id");

ALTER TABLE ops.notifications ADD FOREIGN KEY ("task_id") REFERENCES ops.maintenance_tasks(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX notifications_task_id_idx ON ops.notifications("task_id");

ALTER TABLE ops.audit_logs ADD FOREIGN KEY ("actor_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX audit_logs_actor_id_idx ON ops.audit_logs("actor_id");

ALTER TABLE ops.import_previews ADD FOREIGN KEY ("owner_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX import_previews_owner_id_idx ON ops.import_previews("owner_id");

ALTER TABLE ops.idempotency_records ADD FOREIGN KEY ("principal_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX idempotency_records_principal_id_idx ON ops.idempotency_records("principal_id");

ALTER TABLE ops.media ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX media_branch_id_idx ON ops.media("branch_id");

ALTER TABLE ops.monthly_receipts ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX monthly_receipts_branch_id_idx ON ops.monthly_receipts("branch_id");

ALTER TABLE ops.monthly_receipts ADD FOREIGN KEY ("resource_type_id") REFERENCES ops.resource_types(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX monthly_receipts_resource_type_id_idx ON ops.monthly_receipts("resource_type_id");

ALTER TABLE ops.service_requests ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX service_requests_branch_id_idx ON ops.service_requests("branch_id");

ALTER TABLE ops.service_requests ADD FOREIGN KEY ("author_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX service_requests_author_id_idx ON ops.service_requests("author_id");

ALTER TABLE ops.service_requests ADD FOREIGN KEY ("equipment_id") REFERENCES ops.equipment(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX service_requests_equipment_id_idx ON ops.service_requests("equipment_id");

ALTER TABLE ops.engineering_records ADD FOREIGN KEY ("branch_id") REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX engineering_records_branch_id_idx ON ops.engineering_records("branch_id");

ALTER TABLE ops.engineering_records ADD FOREIGN KEY ("author_id") REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;

CREATE INDEX engineering_records_author_id_idx ON ops.engineering_records("author_id");


ALTER TABLE ops.employees ADD FOREIGN KEY(role_code) REFERENCES ops.roles(code) DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE ops.state_head (
    singleton BOOLEAN PRIMARY KEY DEFAULT true CHECK(singleton),
    schema_version INTEGER NOT NULL, revision BIGINT NOT NULL, seed_version INTEGER NOT NULL,
    methodology_version TEXT NOT NULL, generated_at TIMESTAMPTZ NOT NULL,
    is_demo BOOLEAN NOT NULL DEFAULT false CHECK(NOT is_demo)
);
CREATE TABLE ops.assignments (
    id UUID PRIMARY KEY, ops_id UUID NOT NULL REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED,
    assigned_to_employee_id UUID NOT NULL REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED,
    assigned_by_employee_id UUID REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED,
    role_code TEXT NOT NULL REFERENCES ops.roles(code) DEFERRABLE INITIALLY DEFERRED,
    assigned_at TIMESTAMPTZ, revoked_at TIMESTAMPTZ,
    revoked_by_employee_id UUID REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED,
    position BIGINT NOT NULL
);
CREATE UNIQUE INDEX assignment_active_idx ON ops.assignments(assigned_to_employee_id,ops_id) WHERE revoked_at IS NULL;
CREATE INDEX assignment_ops_idx ON ops.assignments(ops_id);
CREATE INDEX assignment_actor_idx ON ops.assignments(assigned_by_employee_id);
CREATE TABLE ops.employee_regions (
    employee_id UUID NOT NULL REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED,
    region_id UUID NOT NULL REFERENCES ops.regions(id) DEFERRABLE INITIALLY DEFERRED,
    position BIGINT NOT NULL, PRIMARY KEY(employee_id,region_id)
);
CREATE TABLE ops.branch_responsibles (
    ops_id UUID NOT NULL REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED,
    employee_id UUID NOT NULL REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED,
    position BIGINT NOT NULL, PRIMARY KEY(ops_id,employee_id)
);
CREATE TABLE ops.branch_photos (
    ops_id UUID NOT NULL REFERENCES ops.branches(id) DEFERRABLE INITIALLY DEFERRED,
    media_id UUID NOT NULL REFERENCES ops.media(id) DEFERRABLE INITIALLY DEFERRED,
    position BIGINT NOT NULL, PRIMARY KEY(ops_id,media_id)
);
CREATE TABLE ops.request_events (
    id UUID PRIMARY KEY, request_id UUID NOT NULL REFERENCES ops.service_requests(id) DEFERRABLE INITIALLY DEFERRED,
    actor_employee_id UUID NOT NULL REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED,
    at TIMESTAMPTZ NOT NULL, body JSONB NOT NULL
);
CREATE INDEX request_events_time_idx ON ops.request_events(request_id,at);
CREATE INDEX reading_meter_time_idx ON ops.meter_readings(meter_id,measured_at);
CREATE INDEX receipt_month_idx ON ops.monthly_receipts(branch_id,resource_type_id,month);
CREATE INDEX request_assignee_idx ON ops.service_requests(assigned_to_employee_id,work_status);
CREATE TABLE ops.import_runs (source_key TEXT PRIMARY KEY, imported_at TIMESTAMPTZ NOT NULL DEFAULT now());


SET LOCAL search_path=ops,public;


CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY, branch_id UUID NOT NULL REFERENCES ops.branches(id), equipment_id UUID UNIQUE NOT NULL REFERENCES ops.equipment(id),
    external_id TEXT NOT NULL, secret_hash TEXT NOT NULL, profile TEXT NOT NULL,
    interval INTEGER NOT NULL, simulated INTEGER NOT NULL CHECK(simulated=0), registered DOUBLE PRECISION NOT NULL,
    latest DOUBLE PRECISION, last_good DOUBLE PRECISION, latest_json TEXT, good_json TEXT
);
CREATE TABLE IF NOT EXISTS samples (
    device_id TEXT NOT NULL REFERENCES devices(id), event_id TEXT NOT NULL, observed DOUBLE PRECISION NOT NULL,
    received DOUBLE PRECISION NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(device_id, event_id)
);
CREATE INDEX IF NOT EXISTS samples_time ON samples(device_id, observed);
CREATE TABLE IF NOT EXISTS slots (
    device_id TEXT NOT NULL REFERENCES devices(id), bucket INTEGER NOT NULL, observed DOUBLE PRECISION NOT NULL,
    good INTEGER NOT NULL, maintenance INTEGER NOT NULL, PRIMARY KEY(device_id, bucket)
);
CREATE TABLE IF NOT EXISTS daily (
    device_id TEXT NOT NULL REFERENCES devices(id), day INTEGER NOT NULL, good_count INTEGER NOT NULL,
    maintenance_count INTEGER NOT NULL, PRIMARY KEY(device_id, day)
);
CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id), rule TEXT NOT NULL,
    code TEXT, title TEXT NOT NULL, severity TEXT NOT NULL, opened DOUBLE PRECISION NOT NULL,
    last DOUBLE PRECISION NOT NULL, recovered DOUBLE PRECISION, occurrences INTEGER NOT NULL,
    downtime INTEGER, evidence TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS active_rule ON incidents(device_id, rule)
    WHERE recovered IS NULL;
CREATE INDEX IF NOT EXISTS incident_time ON incidents(device_id, opened);
CREATE TABLE IF NOT EXISTS acknowledgements (
    incident_id TEXT NOT NULL REFERENCES incidents(id), user_id UUID NOT NULL REFERENCES ops.employees(id), read DOUBLE PRECISION NOT NULL,
    PRIMARY KEY(incident_id, user_id)
);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS incident_details (
    incident_id TEXT PRIMARY KEY REFERENCES incidents(id), detail TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS monitor_devices (
    device_id TEXT PRIMARY KEY REFERENCES devices(id), remote_id TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source='zont'), capabilities TEXT NOT NULL DEFAULT '[]', rules TEXT NOT NULL,
    last_sync DOUBLE PRECISION, last_attempt DOUBLE PRECISION, last_analysis DOUBLE PRECISION, api_error TEXT,
    scenario TEXT NOT NULL DEFAULT 'normal', demo_start DOUBLE PRECISION, demo_now DOUBLE PRECISION,
    gas_start DOUBLE PRECISION, gas_end DOUBLE PRECISION,
    UNIQUE(source, remote_id)
);
CREATE TABLE IF NOT EXISTS monitor_readings (
    device_id TEXT NOT NULL REFERENCES devices(id), at DOUBLE PRECISION NOT NULL, metric TEXT NOT NULL,
    channel TEXT NOT NULL, value DOUBLE PRECISION, unit TEXT NOT NULL, quality TEXT NOT NULL,
    PRIMARY KEY(device_id, metric, channel, at)
);
CREATE INDEX IF NOT EXISTS monitor_readings_time ON monitor_readings(device_id, at);
CREATE TABLE IF NOT EXISTS monitor_runs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, started DOUBLE PRECISION NOT NULL, finished DOUBLE PRECISION,
    status TEXT NOT NULL, message TEXT NOT NULL DEFAULT '', device_ids TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS monitor_leases (name TEXT PRIMARY KEY, until DOUBLE PRECISION NOT NULL);



ALTER TABLE ops.monitor_devices ADD COLUMN last_full_analysis DOUBLE PRECISION;
ALTER TABLE ops.service_requests ADD FOREIGN KEY(assigned_to_employee_id) REFERENCES ops.employees(id) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE ops.service_requests ADD FOREIGN KEY(incident_id) REFERENCES ops.incidents(id) DEFERRABLE INITIALLY DEFERRED;
CREATE INDEX device_branch_idx ON ops.devices(branch_id);
CREATE VIEW ops.telemetry_readings AS
SELECT r.device_id,d.branch_id AS ops_id,r.metric,r.channel,to_timestamp(r.at) AS measured_at,
       r.value,r.unit,r.quality,COALESCE(m.source,'gateway') AS source
FROM ops.monitor_readings r JOIN ops.devices d ON d.id=r.device_id
LEFT JOIN ops.monitor_devices m ON m.device_id=r.device_id;
CREATE VIEW ops.incident_status AS
SELECT i.*,d.branch_id AS ops_id,CASE WHEN i.recovered IS NULL THEN 'active' ELSE 'recovered' END AS state,
       to_timestamp(i.opened) AS detected_at,to_timestamp(i.recovered) AS recovered_at
FROM ops.incidents i JOIN ops.devices d ON d.id=i.device_id;
CREATE VIEW ops.employee_profiles AS SELECT id AS employee_id,display_name,role_code,network_id,active FROM ops.employees;
CREATE VIEW ops.post_offices AS SELECT id AS ops_id,postal_code,address,network_id FROM ops.branches;

