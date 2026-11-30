import copy
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import jsonschema
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.seed.cli import execute_seed
from app.seed.config import DEFAULT_AS_OF_ISO

HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "options", "head"})
PROJECT_ROOT = Path(__file__).resolve().parents[3]
OPENAPI_PATH = PROJECT_ROOT / "contracts" / "openapi.json"
ALLOWED_ORIGIN = "http://127.0.0.1:5173"
DECIMAL_OUTPUT_PATTERN = r"^-?[0-9]+(\.[0-9]{1,6})?$"

RUNTIME_NULL_GUARDED_OPTIONAL_REQUEST_FIELDS = frozenset(
    {
        ("POST", "/api/v1/branches", "custom_values"),
        ("POST", "/api/v1/equipment", "custom_values"),
    }
)
MULTIPART_UPLOAD_ROUTES = frozenset(
    {
        ("POST", "/api/v1/branches/{id}/photos"),
        ("POST", "/api/v1/imports/readings/preview"),
        ("POST", "/api/v1/branches/{branch_id}/receipts/preview"),
    }
)
CUSTOM_VALIDATED_MIN_FIELDS = frozenset(
    {
        "floors",
        "weekday",
        "visitors",
        "recurrence_days",
        "default_interval_days",
        "previous_rank",
    }
)
SERIALIZED_DECIMAL_OUTPUT_FIELDS = frozenset(
    {
        "area_m2",
        "weekly_open_hours",
        "multiplier",
        "initial_value",
        "value",
        "price_per_unit",
        "cost_rub",
        "known_total_rub",
        "quantity",
        "potential_saving_rub",
        "saving_known_total_rub",
        "total_cost_rub",
        "deviation_pct",
        "expected",
        "intensity_area",
        "intensity_visitors",
        "observed",
        "score",
    }
)
CUSTOM_PATTERN_REQUEST_MONTH_ROUTES = frozenset(
    {
        ("POST", "/api/v1/visitors", "month"),
        ("PATCH", "/api/v1/visitors/{id}", "month"),
    }
)
RESPONSE_NARROWED_ENUM_FIELDS = frozenset({("GET", "/api/v1/roles", "code")})
CUSTOM_VALIDATED_REQUEST_MAX_LENGTH_FIELDS = frozenset(
    {
        ("PATCH", "/api/v1/branches/{id}", "address"),
        ("PATCH", "/api/v1/branches/{id}", "close"),
        ("PATCH", "/api/v1/branches/{id}", "open"),
        ("PATCH", "/api/v1/branches/{id}", "timezone"),
        ("PATCH", "/api/v1/catalogs/branch-types/{id}", "code"),
        ("PATCH", "/api/v1/catalogs/branch-types/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/contractors/{id}", "contact_label"),
        ("PATCH", "/api/v1/catalogs/contractors/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/equipment-types/{id}", "code"),
        ("PATCH", "/api/v1/catalogs/equipment-types/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/maintenance-types/{id}", "code"),
        ("PATCH", "/api/v1/catalogs/maintenance-types/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/resource-types/{id}", "code"),
        ("PATCH", "/api/v1/catalogs/resource-types/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/resource-types/{id}", "unit_label"),
        ("PATCH", "/api/v1/custom-fields/{id}", "key"),
        ("PATCH", "/api/v1/custom-fields/{id}", "label"),
        ("PATCH", "/api/v1/equipment/{id}", "name"),
        ("PATCH", "/api/v1/equipment/{id}", "serial_number"),
        ("PATCH", "/api/v1/meters/{id}", "serial_number"),
        ("PATCH", "/api/v1/tasks/{id}", "title"),
        ("PATCH", "/api/v1/users/{id}", "display_name"),
        ("PATCH", "/api/v1/visitors/{id}", "month"),
        ("POST", "/api/v1/branches", "address"),
        ("POST", "/api/v1/branches", "close"),
        ("POST", "/api/v1/branches", "open"),
        ("POST", "/api/v1/branches", "timezone"),
        ("POST", "/api/v1/catalogs/branch-types", "code"),
        ("POST", "/api/v1/catalogs/branch-types", "name"),
        ("POST", "/api/v1/catalogs/contractors", "contact_label"),
        ("POST", "/api/v1/catalogs/contractors", "name"),
        ("POST", "/api/v1/catalogs/equipment-types", "code"),
        ("POST", "/api/v1/catalogs/equipment-types", "name"),
        ("POST", "/api/v1/catalogs/maintenance-types", "code"),
        ("POST", "/api/v1/catalogs/maintenance-types", "name"),
        ("POST", "/api/v1/catalogs/resource-types", "code"),
        ("POST", "/api/v1/catalogs/resource-types", "name"),
        ("POST", "/api/v1/catalogs/resource-types", "unit_label"),
        ("POST", "/api/v1/custom-fields", "key"),
        ("POST", "/api/v1/custom-fields", "label"),
        ("POST", "/api/v1/equipment", "name"),
        ("POST", "/api/v1/equipment", "serial_number"),
        ("POST", "/api/v1/meters", "serial_number"),
        ("POST", "/api/v1/tasks", "title"),
        ("POST", "/api/v1/tasks/{id}/complete", "note"),
        ("POST", "/api/v1/tasks/{id}/complete", "outcome"),
        ("POST", "/api/v1/users", "display_name"),
        ("POST", "/api/v1/visitors", "month"),
    }
)
RESPONSE_OMITTED_MAX_LENGTH_FIELDS = frozenset(
    {
        ("GET", "/api/v1/analytics/anomalies", "method"),
        ("GET", "/api/v1/analytics/anomalies", "month"),
        ("GET", "/api/v1/analytics/anomalies", "resource_id"),
        ("GET", "/api/v1/analytics/consumption", "month"),
        ("GET", "/api/v1/analytics/consumption", "reason"),
        ("GET", "/api/v1/analytics/consumption", "resource_id"),
        ("GET", "/api/v1/analytics/dashboard", "methodology_version"),
        ("GET", "/api/v1/analytics/dashboard", "month"),
        ("GET", "/api/v1/analytics/dashboard", "name"),
        ("GET", "/api/v1/analytics/dashboard", "reason"),
        ("GET", "/api/v1/analytics/dashboard", "resource_id"),
        ("GET", "/api/v1/analytics/recommendations", "action"),
        ("GET", "/api/v1/analytics/recommendations", "anomaly_key"),
        ("GET", "/api/v1/analytics/recommendations", "assumptions"),
        ("GET", "/api/v1/analytics/recommendations", "formula"),
        ("GET", "/api/v1/analytics/recommendations", "hypothesis"),
        ("GET", "/api/v1/analytics/recommendations", "method_version"),
        ("GET", "/api/v1/analytics/recommendations", "month"),
        ("GET", "/api/v1/analytics/recommendations", "problem"),
        ("GET", "/api/v1/analytics/recommendations", "reason"),
        ("GET", "/api/v1/analytics/recommendations", "resource_id"),
        ("GET", "/api/v1/audit", "action"),
        ("GET", "/api/v1/audit", "entity_type"),
        ("GET", "/api/v1/auth/demo-users", "display_name"),
        ("GET", "/api/v1/auth/demo-users", "scope_label"),
        ("GET", "/api/v1/auth/me", "display_name"),
        ("GET", "/api/v1/branches", "address"),
        ("GET", "/api/v1/branches", "close"),
        ("GET", "/api/v1/branches", "open"),
        ("GET", "/api/v1/branches", "timezone"),
        ("GET", "/api/v1/branches/{id}", "address"),
        ("GET", "/api/v1/branches/{id}", "close"),
        ("GET", "/api/v1/branches/{id}", "open"),
        ("GET", "/api/v1/branches/{id}", "timezone"),
        ("GET", "/api/v1/catalogs/branch-types", "code"),
        ("GET", "/api/v1/catalogs/branch-types", "name"),
        ("GET", "/api/v1/catalogs/branch-types/{id}", "code"),
        ("GET", "/api/v1/catalogs/branch-types/{id}", "name"),
        ("GET", "/api/v1/catalogs/contractors", "contact_label"),
        ("GET", "/api/v1/catalogs/contractors", "name"),
        ("GET", "/api/v1/catalogs/contractors/{id}", "contact_label"),
        ("GET", "/api/v1/catalogs/contractors/{id}", "name"),
        ("GET", "/api/v1/catalogs/equipment-types", "code"),
        ("GET", "/api/v1/catalogs/equipment-types", "name"),
        ("GET", "/api/v1/catalogs/equipment-types/{id}", "code"),
        ("GET", "/api/v1/catalogs/equipment-types/{id}", "name"),
        ("GET", "/api/v1/catalogs/maintenance-types", "code"),
        ("GET", "/api/v1/catalogs/maintenance-types", "name"),
        ("GET", "/api/v1/catalogs/maintenance-types/{id}", "code"),
        ("GET", "/api/v1/catalogs/maintenance-types/{id}", "name"),
        ("GET", "/api/v1/catalogs/resource-types", "code"),
        ("GET", "/api/v1/catalogs/resource-types", "name"),
        ("GET", "/api/v1/catalogs/resource-types", "unit_label"),
        ("GET", "/api/v1/catalogs/resource-types/{id}", "code"),
        ("GET", "/api/v1/catalogs/resource-types/{id}", "name"),
        ("GET", "/api/v1/catalogs/resource-types/{id}", "unit_label"),
        ("GET", "/api/v1/custom-fields", "key"),
        ("GET", "/api/v1/custom-fields", "label"),
        ("GET", "/api/v1/custom-fields/{id}", "key"),
        ("GET", "/api/v1/custom-fields/{id}", "label"),
        ("GET", "/api/v1/equipment", "name"),
        ("GET", "/api/v1/equipment", "serial_number"),
        ("GET", "/api/v1/equipment/{id}", "name"),
        ("GET", "/api/v1/equipment/{id}", "serial_number"),
        ("GET", "/api/v1/leaderboard", "code"),
        ("GET", "/api/v1/leaderboard", "cohort_label"),
        ("GET", "/api/v1/leaderboard", "history_reason"),
        ("GET", "/api/v1/leaderboard", "methodology_version"),
        ("GET", "/api/v1/leaderboard", "my_entry_reason"),
        ("GET", "/api/v1/leaderboard", "scope_label"),
        ("GET", "/api/v1/leaderboard", "settlement_name"),
        ("GET", "/api/v1/leaderboard/methodology", "description"),
        ("GET", "/api/v1/leaderboard/methodology", "metrics"),
        ("GET", "/api/v1/meters", "serial_number"),
        ("GET", "/api/v1/meters/{id}", "serial_number"),
        ("GET", "/api/v1/regions", "climate_zone"),
        ("GET", "/api/v1/regions", "code"),
        ("GET", "/api/v1/regions", "name"),
        ("GET", "/api/v1/roles", "code"),
        ("GET", "/api/v1/roles", "name"),
        ("GET", "/api/v1/settlements", "code"),
        ("GET", "/api/v1/settlements", "name"),
        ("GET", "/api/v1/tasks", "title"),
        ("GET", "/api/v1/tasks/{id}", "title"),
        ("GET", "/api/v1/tasks/{id}/logs", "note"),
        ("GET", "/api/v1/tasks/{id}/logs", "outcome"),
        ("GET", "/api/v1/users", "display_name"),
        ("GET", "/api/v1/users/{id}", "display_name"),
        ("GET", "/api/v1/visitors", "month"),
        ("GET", "/api/v1/visitors/{id}", "month"),
        ("PATCH", "/api/v1/branches/{id}", "address"),
        ("PATCH", "/api/v1/branches/{id}", "close"),
        ("PATCH", "/api/v1/branches/{id}", "open"),
        ("PATCH", "/api/v1/branches/{id}", "timezone"),
        ("PATCH", "/api/v1/catalogs/branch-types/{id}", "code"),
        ("PATCH", "/api/v1/catalogs/branch-types/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/contractors/{id}", "contact_label"),
        ("PATCH", "/api/v1/catalogs/contractors/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/equipment-types/{id}", "code"),
        ("PATCH", "/api/v1/catalogs/equipment-types/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/maintenance-types/{id}", "code"),
        ("PATCH", "/api/v1/catalogs/maintenance-types/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/resource-types/{id}", "code"),
        ("PATCH", "/api/v1/catalogs/resource-types/{id}", "name"),
        ("PATCH", "/api/v1/catalogs/resource-types/{id}", "unit_label"),
        ("PATCH", "/api/v1/custom-fields/{id}", "key"),
        ("PATCH", "/api/v1/custom-fields/{id}", "label"),
        ("PATCH", "/api/v1/equipment/{id}", "name"),
        ("PATCH", "/api/v1/equipment/{id}", "serial_number"),
        ("PATCH", "/api/v1/meters/{id}", "serial_number"),
        ("PATCH", "/api/v1/tasks/{id}", "title"),
        ("PATCH", "/api/v1/users/{id}", "display_name"),
        ("PATCH", "/api/v1/visitors/{id}", "month"),
        ("POST", "/api/v1/auth/demo-session", "display_name"),
        ("POST", "/api/v1/branches", "address"),
        ("POST", "/api/v1/branches", "close"),
        ("POST", "/api/v1/branches", "open"),
        ("POST", "/api/v1/branches", "timezone"),
        ("POST", "/api/v1/branches/{id}/photos", "filename"),
        ("POST", "/api/v1/branches/{id}/photos", "sha256"),
        ("POST", "/api/v1/catalogs/branch-types", "code"),
        ("POST", "/api/v1/catalogs/branch-types", "name"),
        ("POST", "/api/v1/catalogs/contractors", "contact_label"),
        ("POST", "/api/v1/catalogs/contractors", "name"),
        ("POST", "/api/v1/catalogs/equipment-types", "code"),
        ("POST", "/api/v1/catalogs/equipment-types", "name"),
        ("POST", "/api/v1/catalogs/maintenance-types", "code"),
        ("POST", "/api/v1/catalogs/maintenance-types", "name"),
        ("POST", "/api/v1/catalogs/resource-types", "code"),
        ("POST", "/api/v1/catalogs/resource-types", "name"),
        ("POST", "/api/v1/catalogs/resource-types", "unit_label"),
        ("POST", "/api/v1/custom-fields", "key"),
        ("POST", "/api/v1/custom-fields", "label"),
        ("POST", "/api/v1/equipment", "name"),
        ("POST", "/api/v1/equipment", "serial_number"),
        ("POST", "/api/v1/meters", "serial_number"),
        ("POST", "/api/v1/tasks", "title"),
        ("POST", "/api/v1/tasks/{id}/complete", "title"),
        ("POST", "/api/v1/users", "display_name"),
        ("POST", "/api/v1/visitors", "month"),
        ("PUT", "/api/v1/branches/{id}/custom-values", "address"),
        ("PUT", "/api/v1/branches/{id}/custom-values", "close"),
        ("PUT", "/api/v1/branches/{id}/custom-values", "open"),
        ("PUT", "/api/v1/branches/{id}/custom-values", "timezone"),
        ("PUT", "/api/v1/equipment/{id}/custom-values", "name"),
        ("PUT", "/api/v1/equipment/{id}/custom-values", "serial_number"),
        ("PUT", "/api/v1/tasks/{id}/custom-values", "title"),
    }
)


def _load_spec() -> dict[str, Any]:
    with OPENAPI_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _assert_schema(spec: dict[str, Any], schema_name: str, payload: Any) -> None:
    schema = {"$ref": f"#/components/schemas/{schema_name}", **spec}
    validator_cls = jsonschema.validators.validator_for(spec)
    validator_cls(schema).validate(payload)


def _resolve_ref(doc: dict[str, Any], node: Any, seen: frozenset[str] = frozenset()) -> Any:
    if not isinstance(node, dict):
        return node
    current = node
    while "$ref" in current:
        ref = current["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            raise AssertionError(f"Unsupported non-local $ref: {ref}")
        if ref in seen:
            raise AssertionError(f"Cyclic $ref detected: {ref}")
        seen = seen | {ref}
        target: Any = doc
        for part in ref[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        extra = {k: v for k, v in current.items() if k != "$ref"}
        current = {**target, **extra}
    return current


def _semantic_schema(
    doc: dict[str, Any],
    node: Any,
    seen: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    resolved = _resolve_ref(doc, node, seen)
    if not isinstance(resolved, dict):
        return {"raw": resolved}
    if "anyOf" in resolved and isinstance(resolved["anyOf"], list):
        branches = [_semantic_schema(doc, branch, seen) for branch in resolved["anyOf"]]
        non_null = [b for b in branches if b != {"types": ("null",)}]
        has_null = len(non_null) < len(branches)
        if len(non_null) == 1:
            merged = dict(non_null[0])
            if has_null:
                merged["types"] = tuple(sorted(set(merged.get("types", ())) | {"null"}))
            return merged
        return {"anyOf": branches}

    view: dict[str, Any] = {}
    if "type" in resolved:
        raw_type = resolved["type"]
        type_list = [raw_type] if isinstance(raw_type, str) else list(raw_type)
        view["types"] = tuple(sorted(type_list))
    if "const" in resolved:
        view["enum"] = (resolved["const"],)
    elif "enum" in resolved and isinstance(resolved["enum"], list):
        view["enum"] = tuple(sorted(resolved["enum"], key=str))
    for attr in ("format", "contentMediaType", "pattern"):
        if attr in resolved:
            view[attr] = resolved[attr]
    for int_attr in ("minLength", "maxLength"):
        if int_attr in resolved:
            view[int_attr] = int(resolved[int_attr])
    for num_attr in ("minimum", "maximum"):
        if num_attr in resolved:
            view[num_attr] = float(resolved[num_attr])
    if "additionalProperties" in resolved:
        ap = resolved["additionalProperties"]
        view["additionalProperties"] = (
            _semantic_schema(doc, ap, seen) if isinstance(ap, dict) else ap
        )
    if "required" in resolved and isinstance(resolved["required"], list):
        view["required"] = tuple(sorted(resolved["required"]))
    if "properties" in resolved and isinstance(resolved["properties"], dict):
        view["properties"] = {
            key: _semantic_schema(doc, prop_schema, seen)
            for key, prop_schema in resolved["properties"].items()
        }
    if "items" in resolved and isinstance(resolved["items"], dict):
        view["items"] = _semantic_schema(doc, resolved["items"], seen)
    return view


def _compare_constraints(
    spec_schema: dict[str, Any],
    runtime_schema: dict[str, Any],
    location: str,
    *,
    method_upper: str,
    path: str,
    is_request: bool,
    is_multipart: bool,
) -> list[str]:
    errors: list[str] = []
    field_name = location.rsplit(".", 1)[-1].removesuffix("[]")

    spec_format = spec_schema.get("format")
    runtime_format = runtime_schema.get("format")
    if spec_format is not None and spec_format != runtime_format:
        is_binary_upload = (
            is_multipart
            and spec_format == "binary"
            and runtime_schema.get("contentMediaType") == "application/octet-stream"
        )
        is_serialized_dt_output = not is_request and spec_format in ("date", "date-time")
        if not is_binary_upload and not is_serialized_dt_output:
            errors.append(f"{location}: format mismatch {spec_format!r} != {runtime_format!r}")
    elif is_request and spec_format is None and runtime_format is not None:
        errors.append(f"{location}: unexpected request format {runtime_format!r}")

    spec_pattern = spec_schema.get("pattern")
    runtime_pattern = runtime_schema.get("pattern")
    if spec_pattern is not None and spec_pattern != runtime_pattern:
        is_if_match = is_request and location.endswith("param:('If-Match', 'header')")
        is_serialized_decimal_out = (
            not is_request
            and spec_pattern == DECIMAL_OUTPUT_PATTERN
            and field_name in SERIALIZED_DECIMAL_OUTPUT_FIELDS
        )
        is_postal_out = not is_request and field_name == "postal_code"
        if not is_if_match and not is_serialized_decimal_out and not is_postal_out:
            errors.append(f"{location}: pattern mismatch {spec_pattern!r} != {runtime_pattern!r}")
    elif (
        is_request
        and spec_pattern is None
        and runtime_pattern is not None
        and (method_upper, path, field_name) not in CUSTOM_PATTERN_REQUEST_MONTH_ROUTES
    ):
        errors.append(f"{location}: unexpected request pattern {runtime_pattern!r}")

    spec_min_len = spec_schema.get("minLength")
    runtime_min_len = runtime_schema.get("minLength")
    if spec_min_len is not None and runtime_min_len != spec_min_len:
        errors.append(f"{location}: minLength mismatch {spec_min_len} != {runtime_min_len}")
    if is_request and spec_min_len is None and runtime_min_len is not None:
        errors.append(f"{location}: unexpected request minLength {runtime_min_len}")

    spec_max_len = spec_schema.get("maxLength")
    runtime_max_len = runtime_schema.get("maxLength")
    if spec_max_len is not None:
        if runtime_max_len is None:
            allowed_max_len = (
                CUSTOM_VALIDATED_REQUEST_MAX_LENGTH_FIELDS
                if is_request
                else RESPONSE_OMITTED_MAX_LENGTH_FIELDS
            )
            if (method_upper, path, field_name) not in allowed_max_len:
                errors.append(f"{location}: missing maxLength {spec_max_len}")
        elif runtime_max_len > spec_max_len or (is_request and runtime_max_len != spec_max_len):
            errors.append(f"{location}: maxLength mismatch {spec_max_len} != {runtime_max_len}")
    elif is_request and runtime_max_len is not None:
        errors.append(f"{location}: unexpected request maxLength {runtime_max_len}")

    spec_min = spec_schema.get("minimum")
    runtime_min = runtime_schema.get("minimum")
    if spec_min is not None:
        if runtime_min is None:
            if not (spec_min == 0.0 and field_name in CUSTOM_VALIDATED_MIN_FIELDS):
                errors.append(f"{location}: missing minimum {spec_min}")
        elif is_request and runtime_min != spec_min:
            errors.append(f"{location}: request minimum mismatch {spec_min} != {runtime_min}")
        elif not is_request and runtime_min < spec_min:
            errors.append(f"{location}: relaxed minimum {runtime_min} < {spec_min}")
    elif is_request and runtime_min is not None:
        errors.append(f"{location}: unexpected request minimum {runtime_min}")

    spec_max = spec_schema.get("maximum")
    runtime_max = runtime_schema.get("maximum")
    if spec_max is not None:
        if runtime_max is None:
            errors.append(f"{location}: missing maximum {spec_max}")
        elif is_request and runtime_max != spec_max:
            errors.append(f"{location}: request maximum mismatch {spec_max} != {runtime_max}")
        elif not is_request and runtime_max > spec_max:
            errors.append(f"{location}: relaxed maximum {runtime_max} > {spec_max}")
    elif is_request and runtime_max is not None:
        errors.append(f"{location}: unexpected request maximum {runtime_max}")

    return errors


def _compare_schemas(
    spec_schema: dict[str, Any],
    runtime_schema: dict[str, Any],
    location: str,
    *,
    method_upper: str,
    path: str,
    is_request: bool,
    is_multipart: bool = False,
) -> list[str]:
    errors: list[str] = []
    if not spec_schema:
        return errors
    if "anyOf" in spec_schema or "anyOf" in runtime_schema:
        if spec_schema != runtime_schema:
            errors.append(f"{location}: anyOf mismatch {spec_schema} != {runtime_schema}")
        return errors

    spec_types = spec_schema.get("types")
    runtime_types = runtime_schema.get("types")
    field_name = location.rsplit(".", 1)[-1].removesuffix("[]")
    is_patch_request = (
        is_request
        and method_upper == "PATCH"
        and runtime_types is not None
        and spec_types is not None
    )
    if is_patch_request:
        valid_patch_types = spec_types == runtime_types or (
            "null" not in spec_types and set(runtime_types) - {"null"} == set(spec_types)
        )
        if not valid_patch_types:
            errors.append(f"{location}: PATCH types mismatch {spec_types} != {runtime_types}")
    elif (
        is_request
        and (method_upper, path, field_name) in RUNTIME_NULL_GUARDED_OPTIONAL_REQUEST_FIELDS
    ):
        if set(runtime_types or ()) - {"null"} != set(spec_types or ()):
            errors.append(f"{location}: types mismatch {spec_types} != {runtime_types}")
    elif is_request and "param:(" in location and not is_multipart:
        if runtime_types != spec_types and set(runtime_types or ()) - {"null"} != set(
            spec_types or ()
        ):
            errors.append(f"{location}: param types mismatch {spec_types} != {runtime_types}")
    elif spec_types != runtime_types:
        errors.append(f"{location}: types mismatch {spec_types} != {runtime_types}")

    spec_enum = spec_schema.get("enum")
    runtime_enum = runtime_schema.get("enum")
    if spec_enum is not None:
        if runtime_enum is None:
            errors.append(f"{location}: missing enum {spec_enum}")
        elif is_request and runtime_enum != spec_enum:
            errors.append(f"{location}: request enum mismatch {spec_enum} != {runtime_enum}")
        elif not is_request and not set(runtime_enum).issubset(set(spec_enum)):
            errors.append(f"{location}: response enum mismatch {spec_enum} != {runtime_enum}")
    elif runtime_enum is not None and (
        is_request or (method_upper, path, field_name) not in RESPONSE_NARROWED_ENUM_FIELDS
    ):
        errors.append(f"{location}: unexpected enum {runtime_enum}")

    if (
        not is_multipart
        and "additionalProperties" in spec_schema
        and spec_schema["additionalProperties"] != runtime_schema.get("additionalProperties")
    ):
        errors.append(
            f"{location}: additionalProperties mismatch "
            f"{spec_schema['additionalProperties']} != "
            f"{runtime_schema.get('additionalProperties')}"
        )

    if spec_schema.get("required") != runtime_schema.get("required"):
        errors.append(
            f"{location}: required mismatch "
            f"{spec_schema.get('required')} != {runtime_schema.get('required')}"
        )

    errors.extend(
        _compare_constraints(
            spec_schema,
            runtime_schema,
            location,
            method_upper=method_upper,
            path=path,
            is_request=is_request,
            is_multipart=is_multipart,
        )
    )

    if "properties" in spec_schema or "properties" in runtime_schema:
        spec_props = spec_schema.get("properties", {})
        runtime_props = runtime_schema.get("properties", {})
        if set(spec_props) != set(runtime_props):
            errors.append(
                f"{location}: properties mismatch {sorted(spec_props)} != {sorted(runtime_props)}"
            )
        for prop in sorted(set(spec_props) & set(runtime_props)):
            errors.extend(
                _compare_schemas(
                    spec_props[prop],
                    runtime_props[prop],
                    f"{location}.{prop}",
                    method_upper=method_upper,
                    path=path,
                    is_request=is_request,
                    is_multipart=is_multipart,
                )
            )

    if "items" in spec_schema or "items" in runtime_schema:
        if "items" not in spec_schema or "items" not in runtime_schema:
            errors.append(f"{location}: items mismatch")
        else:
            errors.extend(
                _compare_schemas(
                    spec_schema["items"],
                    runtime_schema["items"],
                    f"{location}[]",
                    method_upper=method_upper,
                    path=path,
                    is_request=is_request,
                    is_multipart=False,
                )
            )
    return errors


def _assert_openapi_schema_parity(
    spec: dict[str, Any],
    runtime: dict[str, Any],
) -> None:
    expected_paths = {
        f"/api/v1{path}": {
            method.lower(): op for method, op in methods.items() if method.lower() in HTTP_METHODS
        }
        for path, methods in spec["paths"].items()
    }
    runtime_paths = {
        path: {
            method.lower(): op for method, op in methods.items() if method.lower() in HTTP_METHODS
        }
        for path, methods in runtime["paths"].items()
    }

    assert set(runtime_paths.keys()) == set(expected_paths.keys())

    all_errors: list[str] = []
    for path, expected_methods in expected_paths.items():
        actual_methods = runtime_paths[path]
        assert set(actual_methods.keys()) == set(expected_methods.keys())
        for method, expected_op in expected_methods.items():
            method_upper = method.upper()
            actual_op = actual_methods[method]
            if actual_op.get("operationId") != expected_op.get("operationId"):
                all_errors.append(
                    f"{method_upper} {path}: operationId "
                    f"{expected_op.get('operationId')} != {actual_op.get('operationId')}"
                )

            expected_params = {(p["name"], p["in"]): p for p in expected_op.get("parameters", [])}
            actual_params = {
                (p["name"], p["in"]): p
                for p in actual_op.get("parameters", [])
                if p["in"] != "cookie"
            }
            if set(actual_params.keys()) != set(expected_params.keys()):
                all_errors.append(
                    f"{method_upper} {path}: params keys "
                    f"{sorted(expected_params)} != {sorted(actual_params)}"
                )
            for param_key in sorted(set(expected_params) & set(actual_params)):
                exp_p = expected_params[param_key]
                act_p = actual_params[param_key]
                if param_key != ("If-Match", "header") and bool(
                    act_p.get("required", False)
                ) != bool(exp_p.get("required", False)):
                    all_errors.append(f"{method_upper} {path} param {param_key}: required mismatch")
                all_errors.extend(
                    _compare_schemas(
                        _semantic_schema(spec, exp_p.get("schema", {})),
                        _semantic_schema(runtime, act_p.get("schema", {})),
                        f"{method_upper} {path} param:{param_key}",
                        method_upper=method_upper,
                        path=path,
                        is_request=True,
                    )
                )

            exp_rb_obj = expected_op.get("requestBody") or {}
            act_rb_obj = actual_op.get("requestBody") or {}
            if bool(exp_rb_obj.get("required", False)) != bool(act_rb_obj.get("required", False)):
                all_errors.append(
                    f"{method_upper} {path}: requestBody required mismatch "
                    f"{exp_rb_obj.get('required')} != {act_rb_obj.get('required')}"
                )
            exp_rb = exp_rb_obj.get("content", {})
            act_rb = act_rb_obj.get("content", {})
            if set(exp_rb.keys()) != set(act_rb.keys()):
                all_errors.append(
                    f"{method_upper} {path}: requestBody media types "
                    f"{sorted(exp_rb)} != {sorted(act_rb)}"
                )
            for ct in sorted(set(exp_rb) & set(act_rb)):
                all_errors.extend(
                    _compare_schemas(
                        _semantic_schema(spec, exp_rb[ct]["schema"]),
                        _semantic_schema(runtime, act_rb[ct]["schema"]),
                        f"{method_upper} {path} req[{ct}]",
                        method_upper=method_upper,
                        path=path,
                        is_request=True,
                        is_multipart=(method_upper, path) in MULTIPART_UPLOAD_ROUTES,
                    )
                )

            for code, exp_resp in expected_op.get("responses", {}).items():
                if not code.startswith("2"):
                    continue
                act_resp = actual_op.get("responses", {}).get(code)
                if act_resp is None:
                    all_errors.append(f"{method_upper} {path}: missing response {code}")
                    continue
                exp_ct = exp_resp.get("content", {})
                act_ct = act_resp.get("content", {})
                if not set(exp_ct).issubset(set(act_ct)):
                    all_errors.append(
                        f"{method_upper} {path} resp {code}: missing media types "
                        f"{sorted(set(exp_ct) - set(act_ct))}"
                    )
                for ct in sorted(set(exp_ct) & set(act_ct)):
                    all_errors.extend(
                        _compare_schemas(
                            _semantic_schema(spec, exp_ct[ct]["schema"]),
                            _semantic_schema(runtime, act_ct[ct]["schema"]),
                            f"{method_upper} {path} resp:{code}[{ct}]",
                            method_upper=method_upper,
                            path=path,
                            is_request=False,
                        )
                    )

    assert not all_errors, "\n".join(all_errors)


@pytest.mark.contract
def test_runtime_openapi_matches_normative_contract(api_client: TestClient) -> None:
    spec = _load_spec()
    runtime_resp = api_client.get("/openapi.json")
    assert runtime_resp.status_code == 200
    runtime = runtime_resp.json()
    _assert_openapi_schema_parity(spec, runtime)


@pytest.mark.contract
def test_runtime_openapi_parity_detects_incompatible_schema_mutations(
    api_client: TestClient,
) -> None:
    spec = _load_spec()
    baseline = api_client.get("/openapi.json").json()

    mutated_type = copy.deepcopy(baseline)
    mutated_type["components"]["schemas"]["HealthResponse"]["properties"]["status"] = {
        "type": "integer"
    }
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_type)

    mutated_required = copy.deepcopy(baseline)
    mutated_required["components"]["schemas"]["HealthResponse"]["required"] = ["status"]
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_required)

    mutated_enum = copy.deepcopy(baseline)
    mutated_enum["components"]["schemas"]["BranchDTO"]["properties"]["heating_kind"] = {
        "type": "string",
        "enum": ["central", "unknown_kind"],
    }
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_enum)

    mutated_req_type = copy.deepcopy(baseline)
    mutated_req_type["components"]["schemas"]["BranchCreateDTO"]["properties"]["floors"] = {
        "type": "boolean"
    }
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_req_type)

    mutated_extra_prop = copy.deepcopy(baseline)
    mutated_extra_prop["components"]["schemas"]["HealthResponse"]["properties"]["unexpected"] = {
        "type": "string"
    }
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_extra_prop)

    mutated_drop_max = copy.deepcopy(baseline)
    for param in mutated_drop_max["paths"]["/api/v1/branches"]["get"]["parameters"]:
        if param["name"] == "limit":
            param["schema"].pop("maximum", None)
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_drop_max)

    mutated_drop_min = copy.deepcopy(baseline)
    for param in mutated_drop_min["paths"]["/api/v1/branches"]["get"]["parameters"]:
        if param["name"] == "limit":
            param["schema"].pop("minimum", None)
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_drop_min)

    mutated_drop_uuid = copy.deepcopy(baseline)
    mutated_drop_uuid["components"]["schemas"]["ReadingCreateDTO"]["properties"]["meter_id"] = {
        "type": "string"
    }
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_drop_uuid)

    mutated_drop_pattern = copy.deepcopy(baseline)
    for param in mutated_drop_pattern["paths"]["/api/v1/analytics/dashboard"]["get"]["parameters"]:
        if param["name"] == "month":
            param["schema"].pop("pattern", None)
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_drop_pattern)

    mutated_drop_maxlen = copy.deepcopy(baseline)
    for param in mutated_drop_maxlen["paths"]["/api/v1/branches"]["get"]["parameters"]:
        if param["name"] == "q":
            param["schema"].pop("maxLength", None)
            for branch in param["schema"].get("anyOf", ()):
                if isinstance(branch, dict):
                    branch.pop("maxLength", None)
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_drop_maxlen)

    mutated_new_req_enum = copy.deepcopy(baseline)
    mutated_new_req_enum["components"]["schemas"]["BranchCreateDTO"]["properties"]["address"] = {
        "type": "string",
        "enum": ["only"],
    }
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_new_req_enum)

    mutated_reqbody_optional = copy.deepcopy(baseline)
    mutated_reqbody_optional["paths"]["/api/v1/branches"]["post"]["requestBody"]["required"] = False
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_reqbody_optional)

    mutated_narrow_limit_min = copy.deepcopy(baseline)
    for param in mutated_narrow_limit_min["paths"]["/api/v1/branches"]["get"]["parameters"]:
        if param["name"] == "limit":
            param["schema"]["minimum"] = 2
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_narrow_limit_min)

    mutated_narrow_limit_max = copy.deepcopy(baseline)
    for param in mutated_narrow_limit_max["paths"]["/api/v1/branches"]["get"]["parameters"]:
        if param["name"] == "limit":
            param["schema"]["maximum"] = 99
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_narrow_limit_max)

    mutated_drop_sort_maxlen = copy.deepcopy(baseline)
    for param in mutated_drop_sort_maxlen["paths"]["/api/v1/branches"]["get"]["parameters"]:
        if param["name"] == "sort":
            param["schema"].pop("maxLength", None)
            for branch in param["schema"].get("anyOf", ()):
                if isinstance(branch, dict):
                    branch.pop("maxLength", None)
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_drop_sort_maxlen)

    mutated_drop_import_err_maxlen = copy.deepcopy(baseline)
    mutated_drop_import_err_maxlen["components"]["schemas"]["ImportErrorDTO"]["properties"][
        "message"
    ].pop("maxLength", None)
    with pytest.raises(AssertionError):
        _assert_openapi_schema_parity(spec, mutated_drop_import_err_maxlen)

    assert _compare_schemas(
        {"types": ("string",), "maxLength": 2000},
        {"types": ("string",)},
        "POST /api/v1/synthetic req[application/json].payload",
        method_upper="POST",
        path="/api/v1/synthetic",
        is_request=True,
    )
    assert _compare_schemas(
        {"types": ("string",), "maxLength": 2000},
        {"types": ("string",)},
        "GET /api/v1/synthetic resp:200[application/json].payload",
        method_upper="GET",
        path="/api/v1/synthetic",
        is_request=False,
    )


@pytest.mark.contract
def test_integrated_runtime_seed_auth_contracts_headers_and_restart_persistence(
    test_settings: Settings,
) -> None:
    spec = _load_spec()
    assert test_settings.state_file is not None
    as_of = datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00"))
    created, manifest = execute_seed(state_file=test_settings.state_file, as_of=as_of)
    assert created is True
    assert manifest is not None

    created_again, manifest_again = execute_seed(state_file=test_settings.state_file, as_of=as_of)
    assert created_again is False
    assert manifest_again is None

    app = create_app(test_settings)
    with TestClient(app) as client:
        unauth = client.get("/api/v1/branches")
        assert unauth.status_code == 401
        _assert_schema(spec, "Error", unauth.json())

        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert "X-Request-ID" in health.headers
        _assert_schema(spec, "Health", health.json())

        demo_users = client.get("/api/v1/auth/demo-users")
        assert demo_users.status_code == 200
        _assert_schema(spec, "DemoUsers", demo_users.json())
        manager_entry = next(
            item for item in demo_users.json()["items"] if item["role_code"] == "network_owner"
        )
        employee_entry = next(
            item for item in demo_users.json()["items"] if item["role_code"] == "employee"
        )

        login_emp = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": employee_entry["id"]},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert login_emp.status_code == 200
        forbidden = client.post(
            "/api/v1/catalogs/branch-types",
            json={"code": "x", "name": "x", "active": True},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert forbidden.status_code == 403
        _assert_schema(spec, "Error", forbidden.json())

        login = client.post(
            "/api/v1/auth/demo-session",
            json={"user_id": manager_entry["id"]},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert login.status_code == 200
        assert "set-cookie" in login.headers
        assert "httponly" in login.headers["set-cookie"].lower()
        _assert_schema(spec, "Session", login.json())

        me = client.get("/api/v1/auth/me")
        assert me.status_code == 200
        assert me.headers["ETag"].startswith('"')
        _assert_schema(spec, "User", me.json())

        notifications = client.get("/api/v1/notifications?limit=20&offset=0")
        assert notifications.status_code == 200
        _assert_schema(spec, "NotificationList", notifications.json())
        if notifications.json()["items"]:
            notif = notifications.json()["items"][0]
            missing_body_notif = client.post(
                f"/api/v1/notifications/{notif['id']}/read",
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": f'"{notif["version"]}"',
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert missing_body_notif.status_code == 422
            _assert_schema(spec, "Error", missing_body_notif.json())

            null_body_notif = client.post(
                f"/api/v1/notifications/{notif['id']}/read",
                json=None,
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": f'"{notif["version"]}"',
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert null_body_notif.status_code == 422
            _assert_schema(spec, "Error", null_body_notif.json())

            extra_field_notif = client.post(
                f"/api/v1/notifications/{notif['id']}/read",
                json={"unexpected": 1},
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": f'"{notif["version"]}"',
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert extra_field_notif.status_code == 422
            _assert_schema(spec, "Error", extra_field_notif.json())

            after_invalid_notifs = client.get("/api/v1/notifications?limit=20&offset=0").json()
            unchanged = next(
                item for item in after_invalid_notifs["items"] if item["id"] == notif["id"]
            )
            assert unchanged["version"] == notif["version"]
            assert unchanged["read_at"] == notif["read_at"]

            read_notif = client.post(
                f"/api/v1/notifications/{notif['id']}/read",
                json={},
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "If-Match": f'"{notif["version"]}"',
                    "Idempotency-Key": str(uuid4()),
                },
            )
            assert read_notif.status_code == 200
            assert read_notif.headers["ETag"].startswith('"')
            _assert_schema(spec, "Notification", read_notif.json())

        branches = client.get("/api/v1/branches?limit=5&offset=0")
        assert branches.status_code == 200
        _assert_schema(spec, "BranchList", branches.json())
        first_branch = branches.json()["items"][0]
        first_branch_id = first_branch["id"]

        null_custom_values = client.post(
            "/api/v1/branches",
            json={
                "postal_code": "179999",
                "settlement_id": first_branch["settlement_id"],
                "branch_type_id": first_branch["branch_type_id"],
                "address": "ул. Тест, 1",
                "area_m2": "100",
                "heated_area_m2": "30",
                "placement_type": "embedded",
                "floors": 1,
                "weekly_open_hours": "40",
                "timezone": first_branch["timezone"],
                "schedule": [{"weekday": 1, "open": "09:00", "close": "18:00"}],
                "responsible_user_ids": first_branch["responsible_user_ids"],
                "heating_kind": first_branch["heating_kind"],
                "custom_values": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert null_custom_values.status_code == 422
        _assert_schema(spec, "Error", null_custom_values.json())

        bad_custom_branch = client.post(
            "/api/v1/branches",
            json={
                "postal_code": "BAD123",
                "settlement_id": first_branch["settlement_id"],
                "branch_type_id": first_branch["branch_type_id"],
                "address": "ул. Тест, 2",
                "area_m2": "100",
                "heated_area_m2": "30",
                "placement_type": "embedded",
                "floors": 0,
                "weekly_open_hours": "40",
                "timezone": first_branch["timezone"],
                "schedule": [{"weekday": 1, "open": "09:00", "close": "18:00"}],
                "responsible_user_ids": first_branch["responsible_user_ids"],
                "heating_kind": first_branch["heating_kind"],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_custom_branch.status_code == 422
        _assert_schema(spec, "Error", bad_custom_branch.json())

        bad_visitors = client.post(
            "/api/v1/visitors",
            json={"branch_id": first_branch_id, "month": "2026-13", "visitors": -1},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_visitors.status_code == 403
        _assert_schema(spec, "Error", bad_visitors.json())

        oversized_address_branch = client.post(
            "/api/v1/branches",
            json={
                "postal_code": "179998",
                "settlement_id": first_branch["settlement_id"],
                "branch_type_id": first_branch["branch_type_id"],
                "address": "А" * 2001,
                "area_m2": "100",
                "heated_area_m2": "30",
                "placement_type": "embedded",
                "floors": 1,
                "weekly_open_hours": "40",
                "timezone": first_branch["timezone"],
                "schedule": [{"weekday": 1, "open": "09:00", "close": "18:00"}],
                "responsible_user_ids": first_branch["responsible_user_ids"],
                "heating_kind": first_branch["heating_kind"],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert oversized_address_branch.status_code == 422
        _assert_schema(spec, "Error", oversized_address_branch.json())

        bad_schedule_branch = client.post(
            "/api/v1/branches",
            json={
                "postal_code": "179998",
                "settlement_id": first_branch["settlement_id"],
                "branch_type_id": first_branch["branch_type_id"],
                "address": "ул. Тест, 3",
                "area_m2": "100",
                "heated_area_m2": "30",
                "placement_type": "embedded",
                "floors": 1,
                "weekly_open_hours": "40",
                "timezone": "Invalid/Timezone",
                "schedule": [{"weekday": 1, "open": "09:000", "close": "18:00"}],
                "responsible_user_ids": first_branch["responsible_user_ids"],
                "heating_kind": first_branch["heating_kind"],
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_schedule_branch.status_code == 422
        _assert_schema(spec, "Error", bad_schedule_branch.json())

        equipment_types = client.get("/api/v1/catalogs/equipment-types?limit=1&offset=0").json()
        oversized_equipment = client.post(
            "/api/v1/equipment",
            json={
                "branch_id": first_branch_id,
                "name": "X" * 201,
                "equipment_type_id": equipment_types["items"][0]["id"],
                "serial_number": None,
                "installed_on": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert oversized_equipment.status_code == 422
        _assert_schema(spec, "Error", oversized_equipment.json())

        maintenance_types = client.get("/api/v1/catalogs/maintenance-types?limit=1&offset=0").json()
        oversized_task = client.post(
            "/api/v1/tasks",
            json={
                "branch_id": first_branch_id,
                "maintenance_type_id": maintenance_types["items"][0]["id"],
                "title": "X" * 2001,
                "assigned_user_id": manager_entry["id"],
                "contractor_id": None,
                "due_at": "2026-12-01T10:00:00Z",
                "status": "open",
                "recurrence_days": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert oversized_task.status_code == 422
        _assert_schema(spec, "Error", oversized_task.json())

        branch_detail = client.get(f"/api/v1/branches/{first_branch_id}")
        assert branch_detail.status_code == 200
        branch_etag = branch_detail.headers["ETag"]
        assert branch_etag == f'"{first_branch["version"]}"'

        missing_if_match = client.patch(
            f"/api/v1/branches/{first_branch_id}",
            json={"address": "Новый адрес"},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert missing_if_match.status_code == 428
        _assert_schema(spec, "Error", missing_if_match.json())

        malformed_if_match = client.patch(
            f"/api/v1/branches/{first_branch_id}",
            json={"address": "Новый адрес"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": "1"},
        )
        assert malformed_if_match.status_code == 422
        _assert_schema(spec, "Error", malformed_if_match.json())

        stale_if_match = client.patch(
            f"/api/v1/branches/{first_branch_id}",
            json={"address": "Новый адрес"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"999"'},
        )
        assert stale_if_match.status_code == 412
        _assert_schema(spec, "Error", stale_if_match.json())

        not_found = client.get(f"/api/v1/branches/{uuid4()}")
        assert not_found.status_code == 404
        _assert_schema(spec, "Error", not_found.json())

        employee = next(
            item for item in demo_users.json()["items"] if item["role_code"] == "employee"
        )
        employee_profile = client.get(f"/api/v1/users/{employee['id']}").json()
        employee_branch_id = employee_profile["primary_branch_id"]
        meters = client.get(f"/api/v1/meters?branch_id={employee_branch_id}&limit=10&offset=0")
        assert meters.status_code == 200
        _assert_schema(spec, "MeterList", meters.json())
        target_meter = next(m for m in meters.json()["items"] if m["retired_at"] is None)

        existing_readings = client.get(
            f"/api/v1/readings?meter_id={target_meter['id']}&sort=-measured_at&limit=5&offset=0"
        )
        assert existing_readings.status_code == 200
        _assert_schema(spec, "ReadingList", existing_readings.json())
        latest_reading = existing_readings.json()["items"][0]
        next_value = str(Decimal(latest_reading["value"]) + Decimal("15.5"))

        with TestClient(app) as employee_client:
            employee_login = employee_client.post(
                "/api/v1/auth/demo-session",
                json={"user_id": employee["id"]},
                headers={"Origin": ALLOWED_ORIGIN},
            )
            assert employee_login.status_code == 200
            create_reading = employee_client.post(
                "/api/v1/readings",
                json={
                    "meter_id": target_meter["id"],
                    "measured_at": "2026-11-24T12:00:00Z",
                    "value": next_value,
                    "source": "manual",
                    "quality": "actual",
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            )
        assert create_reading.status_code == 201
        assert create_reading.headers["ETag"] == '"1"'
        created_reading_payload = create_reading.json()
        _assert_schema(spec, "Reading", created_reading_payload)
        created_reading_id = created_reading_payload["id"]

        dashboard = client.get("/api/v1/analytics/dashboard?month=2026-10")
        assert dashboard.status_code == 200
        _assert_schema(spec, "Dashboard", dashboard.json())

        consumption = client.get("/api/v1/analytics/consumption?month=2026-10&limit=10&offset=0")
        assert consumption.status_code == 200
        _assert_schema(spec, "ConsumptionList", consumption.json())

        methodology = client.get("/api/v1/leaderboard/methodology")
        assert methodology.status_code == 200
        _assert_schema(spec, "Methodology", methodology.json())

        leaderboard = client.get(
            f"/api/v1/leaderboard?level=country&month=2026-10&resource_id=electricity"
            f"&metric=intensity_area&cohort_branch_id={first_branch_id}&limit=10&offset=0"
        )
        assert leaderboard.status_code == 200
        _assert_schema(spec, "Leaderboard", leaderboard.json())

        export_consumption = client.get("/api/v1/exports/consumption?format=csv&month=2026-10")
        assert export_consumption.status_code == 200
        assert export_consumption.headers["content-type"].startswith("text/csv")
        assert "attachment;" in export_consumption.headers["content-disposition"]

        export_leaderboard = client.get(
            f"/api/v1/exports/leaderboard?format=xlsx&level=country&month=2026-10"
            f"&resource_id=electricity&metric=intensity_area&cohort_branch_id={first_branch_id}"
        )
        assert export_leaderboard.status_code == 200
        assert (
            export_leaderboard.headers["content-type"]
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        assert "attachment;" in export_leaderboard.headers["content-disposition"]

        saved_cookies = dict(client.cookies)

    restarted_app = create_app(test_settings)
    with TestClient(restarted_app) as restarted_client:
        restarted_client.cookies.update(saved_cookies)
        me_after = restarted_client.get("/api/v1/auth/me")
        assert me_after.status_code == 200

        readings_after = restarted_client.get(
            f"/api/v1/readings?meter_id={target_meter['id']}&sort=-measured_at&limit=5&offset=0"
        )
        assert readings_after.status_code == 200
        persisted_ids = {item["id"] for item in readings_after.json()["items"]}
        assert created_reading_id in persisted_ids

        logout = restarted_client.delete(
            "/api/v1/auth/session",
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert logout.status_code == 204
        assert restarted_client.get("/api/v1/auth/me").status_code == 401
