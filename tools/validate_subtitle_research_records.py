#!/usr/bin/env python3
"""Validate sanitized public NEXUS subtitle research records with stdlib only.

This deliberately supports only the JSON Schema keywords used by this repo's
research-record schema; it is not a general JSON Schema implementation. Runtime
subtitle parsing never consumes these research records.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RECORDS = ROOT / "docs" / "subtitle-intelligence" / "research" / "records"
DEFAULT_SCHEMA = ROOT / "docs" / "subtitle-intelligence" / "research" / "schemas" / "research-record.schema.json"
_SUPPORTED_SCHEMA_KEYS = {
    "$schema", "$id", "title", "description", "type", "properties", "required",
    "additionalProperties", "enum", "const", "minItems", "maxItems", "items",
    "minLength", "maxLength", "minimum", "maximum", "pattern", "format",
}


def _schema_errors(schema: Any, location: str = "$schema") -> list[str]:
    errors: list[str] = []
    if not isinstance(schema, dict):
        return [f"{location}: schema node must be an object"]
    unsupported = set(schema) - _SUPPORTED_SCHEMA_KEYS
    if unsupported:
        errors.append(f"{location}: unsupported schema keyword(s): {', '.join(sorted(unsupported))}")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        errors.append(f"{location}.properties: expected object")
    else:
        for key, child in properties.items():
            errors.extend(_schema_errors(child, f"{location}.properties.{key}"))
    if "items" in schema:
        errors.extend(_schema_errors(schema["items"], f"{location}.items"))
    return errors


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return False


def _validate(value: Any, schema: dict[str, Any], location: str) -> list[str]:
    errors: list[str] = []
    expected = schema.get("type")
    allowed_types = expected if isinstance(expected, list) else [expected] if expected else []
    if allowed_types and not any(_matches_type(value, item) for item in allowed_types):
        return [f"{location}: expected type {' or '.join(allowed_types)}"]

    if "const" in schema and value != schema["const"]:
        errors.append(f"{location}: must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{location}: value is not an allowed enum member")

    if isinstance(value, dict):
        required = schema.get("required", [])
        for key in required:
            if key not in value:
                errors.append(f"{location}: missing required field {key!r}")
        properties = schema.get("properties", {})
        for key in value:
            if key in properties:
                errors.extend(_validate(value[key], properties[key], f"{location}.{key}"))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{location}: unknown field {key!r} is not permitted")

    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{location}: needs at least {schema['minItems']} item(s)")
        if len(value) > schema.get("maxItems", float("inf")):
            errors.append(f"{location}: exceeds maxItems={schema['maxItems']}")
        item_schema = schema.get("items")
        if item_schema:
            for index, item in enumerate(value):
                errors.extend(_validate(item, item_schema, f"{location}[{index}]"))

    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{location}: shorter than minLength={schema['minLength']}")
        if len(value) > schema.get("maxLength", float("inf")):
            errors.append(f"{location}: exceeds maxLength={schema['maxLength']}")
        pattern = schema.get("pattern")
        if pattern and re.search(pattern, value) is None:
            errors.append(f"{location}: does not match required pattern")
        if schema.get("format") == "date-time":
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    raise ValueError("timezone required")
            except ValueError:
                errors.append(f"{location}: expected ISO-8601 date-time with timezone")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{location}: below minimum={schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{location}: above maximum={schema['maximum']}")
    return errors


def validate_record(record: Any, schema: dict[str, Any]) -> list[str]:
    return _validate(record, schema, "$record")


def validate_directory(records_dir: Path, schema_path: Path = DEFAULT_SCHEMA) -> tuple[int, list[str]]:
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return 0, [f"Cannot read schema: {type(exc).__name__}"]
    schema_errors = _schema_errors(schema)
    if schema_errors:
        return 0, schema_errors
    if not records_dir.is_dir():
        return 0, [f"Records directory does not exist: {records_dir}"]

    files = sorted(records_dir.glob("*.json"))
    all_errors: list[str] = []
    seen_ids: set[str] = set()
    for path in files:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            all_errors.append(f"{path.name}: invalid JSON ({type(exc).__name__})")
            continue
        record_errors = validate_record(record, schema)
        record_id = record.get("record_id") if isinstance(record, dict) else None
        if isinstance(record_id, str):
            if record_id in seen_ids:
                record_errors.append(f"$record.record_id: duplicate ID {record_id!r}")
            seen_ids.add(record_id)
        if record_errors:
            all_errors.extend(f"{path.name}: {message}" for message in record_errors)
    return len(files), all_errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records_dir", nargs="?", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    args = parser.parse_args(argv)
    count, errors = validate_directory(args.records_dir, args.schema)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    if count:
        print(f"Validated {count} subtitle research record(s).")
    else:
        print("No accepted public research records to validate yet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
