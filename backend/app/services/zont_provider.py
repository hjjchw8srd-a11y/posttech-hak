import math
import time
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Protocol

import httpx

from app.config import Settings
from app.schemas.zont import Observation, RemoteDevice, TelemetryBatch


class ZontError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class TelemetryProvider(Protocol):
    def fetch(self, device: dict, since: datetime, now: datetime) -> TelemetryBatch: ...


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def delta_rows(rows):
    stamp = None
    for row in rows:
        if not isinstance(row, list) or len(row) < 2 or not number(row[0]):
            continue
        stamp = row[0] if row[0] > 0 else stamp - row[0] if stamp is not None else None
        if stamp is not None:
            yield datetime.fromtimestamp(stamp, UTC), row[1:]


def sensor_metric(sensor):
    functions = {f.get("f") for f in sensor.get("functions", []) if isinstance(f, dict)}
    if "outside" in functions:
        return "outside_c"
    if "heat" in functions:
        return "supply_c"
    if functions & {"control", "control-reserve"}:
        return "room_c"
    return "temperature"


def current_readings(raw):
    readings = []
    for sensor in raw.get("thermometers", []):
        if not sensor.get("is_assigned_to_slot") or not number(sensor.get("last_value_time")):
            continue
        value = sensor.get("last_value")
        valid = sensor.get("last_state") == "ok" and number(value)
        readings.append(
            Observation(
                at=datetime.fromtimestamp(sensor["last_value_time"], UTC),
                metric=sensor_metric(sensor),
                channel=str(sensor.get("uuid", sensor.get("slot", ""))),
                value=value if valid else None,
                unit="°C",
                quality="good" if valid else "missing",
            )
        )
    state = raw.get("io", {}).get("last-boiler-state") or {}
    if number(state.get("time")):
        at = datetime.fromtimestamp(state["time"], UTC)
        ot = state.get("ot") or {}
        values = {
            "target_c": state.get("target_temp"),
            "supply_c": ot.get("bt"),
            "return_c": ot.get("rwt"),
            "outside_c": ot.get("ot"),
        }
        for metric, value in values.items():
            if number(value):
                readings.append(Observation(at=at, metric=metric, value=value, unit="°C"))
        if isinstance(state.get("fail"), bool):
            readings.append(Observation(at=at, metric="boiler_error", value=int(state["fail"])))
        if number(state.get("boiler_work_time")):
            readings.append(
                Observation(
                    at=at, metric="heating_active", value=int(state["boiler_work_time"] > 0)
                )
            )
        if isinstance(ot.get("s"), list):
            readings.append(Observation(at=at, metric="burner_running", value=int("fl" in ot["s"])))
    return readings


class ZontProvider:
    def __init__(self, settings: Settings, transport=None, sleeper=time.sleep):
        self.settings = settings
        self.transport = transport
        self.sleep = sleeper
        self.lock = Lock()
        self.last_request = 0.0

    def request(self, method: str, payload: dict) -> dict:
        if method not in {"devices", "load_data"}:
            raise ZontError("READ_ONLY")
        token = self.settings.zont_token
        if token is None or not token.get_secret_value().strip() or not self.settings.zont_client:
            raise ZontError("ZONT_NOT_CONFIGURED")
        with self.lock:
            for attempt in range(3):
                delay = self.settings.zont_request_seconds - (time.monotonic() - self.last_request)
                if delay > 0:
                    self.sleep(delay)
                self.last_request = time.monotonic()
                try:
                    with httpx.Client(timeout=20, transport=self.transport) as client:
                        response = client.post(
                            f"https://my.zont.online/api/{method}",
                            json=payload,
                            headers={
                                "X-ZONT-Token": token.get_secret_value(),
                                "X-ZONT-Client": self.settings.zont_client,
                            },
                        )
                    if response.status_code in (401, 403):
                        raise ZontError("ZONT_ACCESS_DENIED")
                    if response.status_code == 429 or response.status_code >= 500:
                        if attempt < 2:
                            retry = response.headers.get("Retry-After", "")
                            self.sleep(
                                min(30, max(2**attempt, int(retry) if retry.isdigit() else 0))
                            )
                            continue
                        raise ZontError("ZONT_UNAVAILABLE")
                    if response.status_code != 200:
                        raise ZontError("ZONT_REQUEST_REJECTED")
                    result = response.json()
                    if not isinstance(result, dict):
                        raise ZontError("ZONT_INVALID_RESPONSE")
                    if result.get("ok") is False:
                        raise ZontError("ZONT_REQUEST_REJECTED")
                    return result
                except (httpx.TransportError, ValueError) as exc:
                    if attempt == 2:
                        raise ZontError("ZONT_UNAVAILABLE") from exc
                    self.sleep(2**attempt)
        raise ZontError("ZONT_UNAVAILABLE")

    def devices(self) -> list[dict]:
        result = self.request("devices", {"load_io": True})
        devices = result.get("devices")
        if not isinstance(devices, list) or not all(isinstance(row, dict) for row in devices):
            raise ZontError("ZONT_INVALID_RESPONSE")
        return devices

    @staticmethod
    def describe(raw) -> RemoteDevice:
        try:
            return RemoteDevice(
                id=int(raw.get("id", raw.get("device_id"))),
                name=str(raw.get("name", "ZONT")),
                capabilities=sorted({r.metric for r in current_readings(raw)}),
            )
        except (TypeError, ValueError, KeyError, OverflowError) as exc:
            raise ZontError("ZONT_INVALID_RESPONSE") from exc

    def fetch_raw(self, device: dict, since: datetime, now: datetime, raw: dict) -> TelemetryBatch:
        readings = current_readings(raw)
        sensor_by_id = {
            str(s.get("uuid")): s
            for s in raw.get("thermometers", [])
            if s.get("is_assigned_to_slot")
        }
        result = self.request(
            "load_data",
            {
                "requests": [
                    {
                        "device_id": int(device["remote_id"]),
                        "data_types": ["temperature", "thermostat_work"]
                        if raw.get("io", {}).get("last-boiler-state")
                        else ["temperature"],
                        "mintime": int(max(since, now - timedelta(days=30)).timestamp()),
                        "maxtime": int(now.timestamp()),
                    }
                ]
            },
        )
        responses = result.get("responses", [])
        if (
            not responses
            or not isinstance(responses[0], dict)
            or responses[0].get("ok") is not True
        ):
            raise ZontError("ZONT_HISTORY_UNAVAILABLE")
        temperatures = responses[0].get("temperature", {})
        if not isinstance(temperatures, dict):
            raise ZontError("ZONT_INVALID_RESPONSE")
        for sensor_id, history in temperatures.items():
            if not isinstance(history, dict) or not isinstance(history.get("temperature"), list):
                raise ZontError("ZONT_INVALID_RESPONSE")
            sensor = sensor_by_id.get(str(sensor_id), {})
            for at, values in delta_rows(history["temperature"]):
                value = values[0]
                readings.append(
                    Observation(
                        at=at,
                        metric=sensor_metric(sensor),
                        channel=str(sensor_id),
                        value=value if number(value) else None,
                        quality="good" if number(value) else "missing",
                        unit="°C",
                    )
                )
        work = responses[0].get("thermostat_work") or {}
        for field, metric, unit in [
            ("target_temp", "target_c", "°C"),
            ("fail", "boiler_error", ""),
            ("boiler_work_time", "heating_active", ""),
        ]:
            for at, values in delta_rows(work.get(field, [])):
                value = values[0]
                if field == "fail" and isinstance(value, bool):
                    value = int(value)
                elif field == "boiler_work_time" and number(value):
                    value = int(value > 0)
                if number(value):
                    readings.append(Observation(at=at, metric=metric, value=value, unit=unit))
        for field, metric in [("bt", "supply_c"), ("rwt", "return_c"), ("ot", "outside_c")]:
            for at, values in delta_rows((work.get("ot") or {}).get(field, [])):
                if number(values[0]):
                    readings.append(Observation(at=at, metric=metric, value=values[0], unit="°C"))
        for at, values in delta_rows((work.get("ot") or {}).get("s", [])):
            if isinstance(values[0], list):
                readings.append(
                    Observation(at=at, metric="burner_running", value=int("fl" in values[0]))
                )
        return TelemetryBatch(readings=[r for r in readings if r.at <= now])

    def fetch(self, device: dict, since: datetime, now: datetime) -> TelemetryBatch:
        raw = next(
            (
                row
                for row in self.devices()
                if str(row.get("id", row.get("device_id"))) == device["remote_id"]
            ),
            None,
        )
        if raw is None:
            raise ZontError("ZONT_DEVICE_UNAVAILABLE")
        return self.fetch_raw(device, since, now, raw)


class DemoProvider:
    def fetch(self, device: dict, since: datetime, now: datetime) -> TelemetryBatch:
        if device["scenario"] == "offline":
            return TelemetryBatch(connected=False)
        start = datetime.fromtimestamp(device["demo_start"], UTC)
        first = max(0, int((since - start).total_seconds() // 3600))
        last = int((now - start).total_seconds() // 3600)
        readings = []
        gas_start = device.get("gas_start")
        gas_end = device.get("gas_end")
        for hour in range(first, last + 1):
            at = start + timedelta(hours=hour)
            extra = max(0, min(at.timestamp(), gas_end) - gas_start) / 3600 if gas_start else 0
            values = {
                "room_c": 14 if device["scenario"] == "cold" and hour == last else 22,
                "target_c": 22,
                "outside_c": -5,
                "supply_c": 55,
                "gas_total": 1000 + hour + extra,
            }
            for metric, value in values.items():
                readings.append(
                    Observation(
                        at=at,
                        metric=metric,
                        value=value,
                        unit="м³" if metric == "gas_total" else "°C",
                    )
                )
        return TelemetryBatch(readings=readings, connected=True)
