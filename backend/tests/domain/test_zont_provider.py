from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.services.zont_provider import ZontError, ZontProvider, delta_rows


def provider(handler):
    settings = Settings(
        _env_file=None,
        zont_token=SecretStr("test-secret"),
        zont_client="test@example.org",
        zont_request_seconds=0.1,
    )
    return ZontProvider(settings, transport=httpx.MockTransport(handler), sleeper=lambda _: None)


def test_documented_requests_current_and_delta_history():
    calls = []
    now = datetime(2026, 12, 1, 12, tzinfo=UTC)
    stamp = int(now.timestamp())

    def handler(request):
        calls.append(request)
        assert request.headers["X-ZONT-Token"] == "test-secret"
        assert request.headers["X-ZONT-Client"] == "test@example.org"
        if request.url.path.endswith("devices"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "devices": [
                        {
                            "id": 7,
                            "name": "ZONT H",
                            "thermometers": [
                                {
                                    "uuid": "sensor",
                                    "slot": 0,
                                    "is_assigned_to_slot": True,
                                    "functions": [{"f": "control", "zone": 1}],
                                    "last_value_time": stamp,
                                    "last_state": "ok",
                                    "last_value": 22,
                                }
                            ],
                            "io": {
                                "last-boiler-state": {
                                    "time": stamp,
                                    "fail": False,
                                    "target_temp": 22,
                                    "ot": {"bt": 55},
                                }
                            },
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "responses": [
                    {
                        "ok": True,
                        "device_id": 7,
                        "temperature": {
                            "sensor": {
                                "name": "Датчик",
                                "temperature": [[stamp - 60, 21], [-60, 22]],
                            }
                        },
                    }
                ]
            },
        )

    result = provider(handler).fetch({"remote_id": "7"}, now - timedelta(days=1), now)
    assert {r.metric for r in result.readings} == {"room_c", "boiler_error", "supply_c", "target_c"}
    assert result.readings[-1].at == now
    assert len(calls) == 2
    assert all(r.method == "POST" for r in calls)
    assert list(delta_rows([[1000, 1], [-60, 2]]))[-1][0].timestamp() == 1060


@pytest.mark.parametrize(
    "status,code,retries",
    [
        (401, "ZONT_ACCESS_DENIED", 1),
        (403, "ZONT_ACCESS_DENIED", 1),
        (429, "ZONT_UNAVAILABLE", 3),
        (503, "ZONT_UNAVAILABLE", 3),
    ],
)
def test_errors_and_bounded_retries(status, code, retries):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, text="external-secret-must-not-escape")

    with pytest.raises(ZontError, match=code) as error:
        provider(handler).devices()
    assert "secret" not in str(error.value)
    assert len(calls) == retries


def test_unavailable_and_invalid_responses():
    def timeout(request):
        raise httpx.ReadTimeout("secret-url", request=request)

    with pytest.raises(ZontError, match="ZONT_UNAVAILABLE"):
        provider(timeout).devices()
    with pytest.raises(ZontError, match="ZONT_REQUEST_REJECTED"):
        provider(lambda _: httpx.Response(200, json={"ok": False, "error_ui": "secret"})).devices()
    with pytest.raises(ZontError, match="ZONT_NOT_CONFIGURED"):
        ZontProvider(Settings(_env_file=None)).devices()
