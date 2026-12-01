CREATE TABLE ops.gateway_readings (
    device_id TEXT NOT NULL, event_id TEXT NOT NULL, metric TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '', measured_at TIMESTAMPTZ NOT NULL,
    value DOUBLE PRECISION, unit TEXT NOT NULL, quality TEXT NOT NULL,
    PRIMARY KEY(device_id,event_id,metric),
    FOREIGN KEY(device_id,event_id) REFERENCES ops.samples(device_id,event_id) ON DELETE CASCADE
);
CREATE INDEX gateway_readings_period_idx ON ops.gateway_readings(device_id,measured_at);
CREATE FUNCTION ops.project_gateway_sample() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO ops.gateway_readings(device_id,event_id,metric,measured_at,value,unit,quality)
    SELECT NEW.device_id,NEW.event_id,field.key,to_timestamp(NEW.observed),
           CASE jsonb_typeof(field.value)
             WHEN 'number' THEN (field.value #>> '{}')::double precision
             WHEN 'boolean' THEN CASE WHEN (field.value #>> '{}')::boolean THEN 1 ELSE 0 END
             ELSE NULL END,
           CASE WHEN field.key LIKE '%_c' THEN '°C' ELSE '' END,
           COALESCE(NEW.payload::jsonb->>'quality','uncertain')
    FROM jsonb_each(NEW.payload::jsonb) field
    WHERE field.key IN ('supply_c','return_c','setpoint_c','heat_requested','burner_running')
    ON CONFLICT DO NOTHING;
    RETURN NEW;
END;
$$;
CREATE TRIGGER gateway_sample_project AFTER INSERT ON ops.samples
FOR EACH ROW EXECUTE FUNCTION ops.project_gateway_sample();
CREATE OR REPLACE VIEW ops.telemetry_readings AS
SELECT r.device_id,d.branch_id AS ops_id,r.metric,r.channel,to_timestamp(r.at) AS measured_at,
       r.value,r.unit,r.quality,COALESCE(m.source,'gateway') AS source
FROM ops.monitor_readings r JOIN ops.devices d ON d.id=r.device_id
LEFT JOIN ops.monitor_devices m ON m.device_id=r.device_id
UNION ALL
SELECT r.device_id,d.branch_id,r.metric,r.channel,r.measured_at,r.value,r.unit,r.quality,'gateway'
FROM ops.gateway_readings r JOIN ops.devices d ON d.id=r.device_id;
CREATE TABLE ops.forecast_cache (key TEXT PRIMARY KEY,response TEXT NOT NULL);
CREATE TABLE ops.expectation_cache (
    key TEXT PRIMARY KEY,branch_id UUID NOT NULL REFERENCES ops.branches(id),
    calculated_on TEXT NOT NULL,response TEXT NOT NULL
);
CREATE INDEX expectation_branch_idx ON ops.expectation_cache(branch_id);
