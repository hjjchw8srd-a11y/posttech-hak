import json
from pathlib import Path

from app.main import create_app


def references(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "$ref" and item.startswith("#/components/schemas/"):
                yield item.rsplit("/", 1)[-1]
            else:
                yield from references(item)
    elif isinstance(value, list):
        for item in value:
            yield from references(item)


def update_contract():
    path = Path(__file__).resolve().parents[1] / "contracts" / "openapi.json"
    spec = json.loads(path.read_text("utf-8"))
    runtime = create_app().openapi()
    schemas = spec["components"]["schemas"]
    pending = []
    monitor_names = {"Observation", "MonitorRules", "DeviceBinding", "DemoCommand", "FindingDetail",
                     "MonitorDeviceView", "MonitorRun", "MonitorOverview", "MonitorHistory",
                     "MonitorChartPoint", "RemoteDevice", "ConnectionCheck"}
    for name in monitor_names:
        if name in runtime["components"]["schemas"]:
            schemas[name] = runtime["components"]["schemas"][name]
            pending.extend(references(schemas[name]))
    for route, operations in runtime["paths"].items():
        if not route.startswith("/api/v1/monitoring"):
            continue
        for operation in operations.values():
            for status in ("401", "403", "409", "422", "429"):
                operation["responses"][status] = {
                    "description": "Ошибка запроса или прав доступа",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
                }
        spec["paths"][route.removeprefix("/api/v1")] = operations
        pending.extend(references(operations))
    for name, field in [("Incident", "detail"), ("Incident", "postal_code"),
                         ("Incident", "address"), ("RequestData", "monitoring_simulated")]:
        value = runtime["components"]["schemas"][name]["properties"][field]
        schemas[name]["properties"][field] = value
        pending.extend(references(value))
    while pending:
        name = pending.pop()
        if name not in schemas:
            schemas[name] = runtime["components"]["schemas"][name]
            pending.extend(references(schemas[name]))
    path.write_text(json.dumps(spec, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    update_contract()
