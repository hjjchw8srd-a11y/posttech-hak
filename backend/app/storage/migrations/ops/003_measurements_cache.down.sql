CREATE OR REPLACE VIEW ops.telemetry_readings AS
SELECT r.device_id,d.branch_id AS ops_id,r.metric,r.channel,to_timestamp(r.at) AS measured_at,
       r.value,r.unit,r.quality,COALESCE(m.source,'gateway') AS source
FROM ops.monitor_readings r JOIN ops.devices d ON d.id=r.device_id
LEFT JOIN ops.monitor_devices m ON m.device_id=r.device_id;
DROP TRIGGER gateway_sample_project ON ops.samples;
DROP FUNCTION ops.project_gateway_sample();
DROP TABLE ops.gateway_readings,ops.forecast_cache,ops.expectation_cache;
DELETE FROM public.postcode_migrations WHERE version='003_measurements_cache.up.sql';
