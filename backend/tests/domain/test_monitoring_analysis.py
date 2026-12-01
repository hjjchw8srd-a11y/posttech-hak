from datetime import UTC, datetime, timedelta

from app.domain.clock import resolve_timezone
from app.domain.monitoring_analysis import daily_consumption
from app.schemas.zont import Observation


def test_consumption_handles_timezone_resets_and_gaps():
    start = datetime(2026, 11, 1, tzinfo=resolve_timezone("Asia/Yekaterinburg"))
    readings = [
        Observation(at=start + timedelta(hours=h), metric="gas_total", value=1000 + h)
        for h in range(73)
    ]
    assert [amount for _, amount, _ in daily_consumption(readings, "Asia/Yekaterinburg")] == [
        24,
        24,
        24,
    ]
    assert not daily_consumption(readings[:1], "Asia/Yekaterinburg")
    broken = [r.model_copy(update={"value": 0}) if i == 12 else r for i, r in enumerate(readings)]
    assert len(daily_consumption(broken, "Asia/Yekaterinburg")) == 2
    missing = [r for i, r in enumerate(readings) if not 10 <= i <= 16]
    assert len(daily_consumption(missing, "Asia/Yekaterinburg")) == 2
    assert all(r.at.astimezone(UTC).tzinfo for r in readings)
