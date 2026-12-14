"""Zero-dependency Draft 2020-12 JSON Schema validator subset for EDA-PD-04."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any


class SchemaValidationError(ValueError):
    """Raised when an instance fails JSON Schema validation."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return _is_int(value)
    if expected == "number":
        return _is_number(value)
    if expected == "null":
        return value is None
    return True


def _resolve_ref(ref: str, root_schema: dict[str, Any]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise SchemaValidationError(f"Unsupported external $ref: {ref}")
    node: Any = root_schema
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise SchemaValidationError(f"Unresolved JSON pointer $ref: {ref}")
        node = node[part]
    return node


def _validate_node(value: Any, schema: dict[str, Any], root_schema: dict[str, Any], path: str, errors: list[str]) -> None:
    if not isinstance(schema, dict):
        return

    if "$ref" in schema:
        target = _resolve_ref(schema["$ref"], root_schema)
        _validate_node(value, target, root_schema, path, errors)

    if "const" in schema:
        expected = schema["const"]
        if type(value) is not type(expected) and not (_is_number(value) and _is_number(expected) and not isinstance(value, bool) and not isinstance(expected, bool)):
            errors.append(f"{path}: expected const {expected!r}, got {value!r}")
            return
        if value != expected:
            errors.append(f"{path}: expected const {expected!r}, got {value!r}")
            return

    if "enum" in schema:
        matched = False
        for opt in schema["enum"]:
            if isinstance(opt, bool) != isinstance(value, bool):
                continue
            if value == opt:
                matched = True
                break
        if not matched:
            errors.append(f"{path}: value {value!r} not in enum {schema['enum']}")
            return

    if "type" in schema:
        expected_types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_matches_type(value, t) for t in expected_types):
            errors.append(f"{path}: expected type {expected_types}, got {type(value).__name__}")
            return

    if "anyOf" in schema:
        branch_ok = False
        for sub in schema["anyOf"]:
            sub_errors: list[str] = []
            _validate_node(value, sub, root_schema, path, sub_errors)
            if not sub_errors:
                branch_ok = True
                break
        if not branch_ok:
            errors.append(f"{path}: did not satisfy anyOf branches")

    if "allOf" in schema:
        for sub in schema["allOf"]:
            _validate_node(value, sub, root_schema, path, errors)

    if "if" in schema:
        cond_errors: list[str] = []
        _validate_node(value, schema["if"], root_schema, path, cond_errors)
        if not cond_errors and "then" in schema:
            _validate_node(value, schema["then"], root_schema, path, errors)
        elif cond_errors and "else" in schema:
            _validate_node(value, schema["else"], root_schema, path, errors)

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: string length {len(value)} < minLength {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: string length {len(value)} > maxLength {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: string {value!r} fails pattern {schema['pattern']!r}")

    if _is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value} < minimum {schema['minimum']}")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: {value} <= exclusiveMinimum {schema['exclusiveMinimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: {value} > maximum {schema['maximum']}")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: {value} >= exclusiveMaximum {schema['exclusiveMaximum']}")

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: array length {len(value)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: array length {len(value)} > maxItems {schema['maxItems']}")
        if schema.get("uniqueItems"):
            canonical = [json.dumps(item, sort_keys=True) for item in value]
            if len(set(canonical)) != len(canonical):
                errors.append(f"{path}: array contains duplicate items")
        if "items" in schema:
            for idx, item in enumerate(value):
                _validate_node(item, schema["items"], root_schema, f"{path}[{idx}]", errors)

    if isinstance(value, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}: missing required property '{req}'")
        add_prop = schema.get("additionalProperties", True)
        for key, val in value.items():
            if key in props:
                _validate_node(val, props[key], root_schema, f"{path}.{key}", errors)
            elif add_prop is False:
                errors.append(f"{path}: unexpected additional property '{key}'")
            elif isinstance(add_prop, dict):
                _validate_node(val, add_prop, root_schema, f"{path}.{key}", errors)


def validate_against_schema(instance: Any, schema: dict[str, Any]) -> list[str]:
    """Return a list of schema error strings (empty list means valid)."""
    errors: list[str] = []
    _validate_node(instance, schema, schema, "$", errors)
    return errors


def assert_valid_schema(instance: Any, schema: dict[str, Any], *, label: str = "instance") -> None:
    """Raise SchemaValidationError if instance violates schema."""
    errors = validate_against_schema(instance, schema)
    if errors:
        raise SchemaValidationError(f"{label} schema validation failed: " + "; ".join(errors[:8]))


def load_schema(schema_path: Path) -> dict[str, Any]:
    return json.loads(schema_path.read_text(encoding="utf-8"))
