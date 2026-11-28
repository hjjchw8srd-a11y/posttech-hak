import json
import uuid
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fastapi.testclient import TestClient
from openapi_spec_validator import validate

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OPENAPI_PATH = PROJECT_ROOT / "contracts" / "openapi.json"
HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "options", "head"})


def load_openapi_spec() -> dict[str, Any]:
    with OPENAPI_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def collect_refs(node: Any) -> list[str]:
    refs: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                refs.append(value)
            else:
                refs.extend(collect_refs(value))
    elif isinstance(node, list):
        for item in node:
            refs.extend(collect_refs(item))
    return refs


def resolve_json_pointer(document: dict[str, Any], pointer: str) -> Any:
    if not pointer.startswith("#/"):
        raise AssertionError(f"Unsupported non-local ref: {pointer}")
    current: Any = document
    for raw_part in pointer[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        current = current[part]
    return current


def validate_against_component_schema(
    spec: dict[str, Any],
    schema_name: str,
    payload: Any,
) -> None:
    schema = {"$ref": f"#/components/schemas/{schema_name}", **spec}
    validator_cls = jsonschema.validators.validator_for(spec)
    validator = validator_cls(schema)
    validator.validate(payload)


@pytest.mark.contract
def test_openapi_document_is_valid_31_spec() -> None:
    spec = load_openapi_spec()
    assert spec["openapi"] == "3.1.0"
    validate(spec)


@pytest.mark.contract
def test_openapi_operation_ids_and_refs_are_valid() -> None:
    spec = load_openapi_spec()
    operation_ids: list[str] = []
    for path_item in spec.get("paths", {}).values():
        for method, operation in path_item.items():
            if method.lower() not in HTTP_METHODS:
                continue
            operation_id = operation.get("operationId")
            assert isinstance(operation_id, str) and operation_id
            operation_ids.append(operation_id)

    assert len(operation_ids) == len(set(operation_ids))

    for ref in collect_refs(spec):
        resolve_json_pointer(spec, ref)


@pytest.mark.contract
def test_health_endpoint_matches_contract(api_client: TestClient) -> None:
    spec = load_openapi_spec()
    correlation_id = str(uuid.uuid4())
    response = api_client.get(
        "/api/v1/health",
        headers={"X-Request-ID": correlation_id},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == correlation_id
    payload = response.json()
    assert payload == {"status": "ok", "is_demo": True}
    validate_against_component_schema(spec, "Health", payload)


@pytest.mark.contract
def test_error_responses_match_contract_schema(api_client: TestClient) -> None:
    spec = load_openapi_spec()

    not_found_response = api_client.get("/api/v1/unknown-endpoint")
    assert not_found_response.status_code == 404
    uuid.UUID(not_found_response.headers["X-Request-ID"])
    validate_against_component_schema(spec, "Error", not_found_response.json())

    origin_forbidden_response = api_client.post(
        "/api/v1/branches",
        headers={"Origin": "https://untrusted.example"},
        json={},
    )
    assert origin_forbidden_response.status_code == 403
    origin_payload = origin_forbidden_response.json()
    assert origin_payload["error"]["code"] == "ORIGIN_FORBIDDEN"
    validate_against_component_schema(spec, "Error", origin_payload)


@pytest.mark.contract
def test_openapi_runtime_docs_available(api_client: TestClient) -> None:
    assert api_client.get("/openapi.json").status_code == 200
    assert api_client.get("/docs").status_code == 200
