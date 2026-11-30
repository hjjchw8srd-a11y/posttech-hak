from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.schemas.telemetry import BoilerEvent, GatewayRegistration
from app.storage.boiler_telemetry import BoilerTelemetryStore

START = datetime(2026, 12, 1, 8, tzinfo=UTC)


def test_normal_cycles_no_heat_and_repeated_interruptions(tmp_path):
    store = BoilerTelemetryStore(tmp_path / "test.sqlite3")
    equipment, branch, engineer = uuid4(), uuid4(), uuid4()
    gateway = store.register(
        branch,
        GatewayRegistration(
            equipment_id=equipment,
            external_id="synthetic",
            infer_heat_interruptions=True,
        ),
        START,
        simulated=True,
    )

    def send(minute, running, supply, mode="heating"):
        observed = START + timedelta(minutes=minute)
        store.ingest(
            gateway.token,
            BoilerEvent(
                event_id=uuid4(),
                external_id=gateway.external_id,
                observed_at=observed,
                heat_requested=True,
                burner_running=running,
                mode=mode,
                supply_c=supply,
                return_c=0,
                setpoint_c=55,
                active_codes=[],
            ),
            observed,
        )

    for minute in range(8):
        send(minute, minute % 2 == 0, 55)
    assert store.notices(engineer, {equipment: "Котёл"}, {}) == ([], 0)
    for minute in range(8, 12):
        send(minute, False, 34)
    notices, count = store.notices(engineer, {equipment: "Котёл"}, {})
    assert count == 1
    assert notices[0].rule == "no_heat"
    assert len(notices[0].evidence) == 4
    send(12, True, 46)
    no_heat = store.get_incident(notices[0].id, engineer, {equipment: "Котёл"}, {})
    assert no_heat.recovered_at is not None

    for minute in range(13, 19):
        running = minute % 2 == 0
        send(minute, running, 45 if running else 34)
    data = store.view(
        branch,
        engineer,
        {equipment: "Котёл"},
        {},
        START,
        START + timedelta(hours=1),
        START + timedelta(minutes=20),
    )
    intermittent = next(row for row in data.incidents if row.rule == "intermittent")
    assert intermittent.occurrences >= 3
    assert intermittent.downtime_seconds >= 180
    assert data.downtime_hours > 0
    assert any(item.supply_c == 34 and item.return_c == 0 for item in data.samples)
