from datetime import UTC, datetime
from uuid import uuid4

from app.domain.clock import FixedClock
from app.schemas.telemetry import GatewayRegistration
from app.schemas.zont import MonitorRules
from app.services.zont_monitoring import MonitoringService


def test_idle_scheduler_does_not_lock_json_snapshot(test_settings):
    class UnreadableUnitOfWork:
        def read_snapshot(self):
            raise AssertionError("Простой планировщика не должен блокировать JSON")

    now = datetime(2026, 12, 1, 12, tzinfo=UTC)
    service = MonitoringService(test_settings, UnreadableUnitOfWork(), FixedClock(now))
    service.run(scheduled=True)
    service.run(kind="analysis", scheduled=True)
    device = service.store.register(
        uuid4(),
        GatewayRegistration(
            equipment_id=uuid4(), external_id="demo-zont:test", interval_seconds=900
        ),
        now,
        simulated=True,
    )
    with service.store.connection(write=True) as db:
        db.execute(
            """INSERT INTO monitor_devices(device_id,remote_id,source,rules,last_attempt,
            last_full_analysis) VALUES(?,?,'demo',?,?,?)""",
            (
                str(device.id),
                "demo-test",
                MonitorRules().model_dump_json(),
                now.timestamp(),
                now.timestamp(),
            ),
        )
    service.run(scheduled=True)
    service.run(kind="analysis", scheduled=True)
