#!/usr/bin/env python3
"""Validate JSON data against json-shape-check's deliberately small shape language."""

from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TextIO

SUPPORTED_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
SCHEMA_KEYS = {"type", "required", "properties", "items"}
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SchemaError(ValueError):
    """The supplied shape description is invalid or outside the supported subset."""


def json_path(parent: str, key: str | int) -> str:
    """Append a property or array index using an unambiguous JSONPath-like form."""
    if isinstance(key, int):
        return f"{parent}[{key}]"
    if IDENTIFIER.fullmatch(key):
        return f"{parent}.{key}"
    # ASCII escaping also makes lone surrogate code points safe to print on
    # ordinary UTF-8 terminals (JSON permits them as escaped code units).
    return f"{parent}[{json.dumps(key, ensure_ascii=True)}]"


def _schema_error(path: str, message: str) -> SchemaError:
    return SchemaError(f"{path}: {message}")


def validate_schema(schema: Any, path: str = "$schema") -> None:
    """Check that a schema uses only the documented, well-formed subset."""
    if not isinstance(schema, dict):
        raise _schema_error(path, "schema must be an object")
    unknown = [key for key in schema if key not in SCHEMA_KEYS]
    if unknown:
        raise _schema_error(path, f"unsupported keyword {unknown[0]!r}")
    kind = schema.get("type")
    if not isinstance(kind, str) or kind not in SUPPORTED_TYPES:
        allowed = ", ".join(sorted(SUPPORTED_TYPES))
        raise _schema_error(json_path(path, "type"), f"must be one of: {allowed}")

    if kind == "object":
        required = schema.get("required", [])
        if not isinstance(required, list) or any(not isinstance(key, str) for key in required):
            raise _schema_error(json_path(path, "required"), "must be a list of strings")
        if len(set(required)) != len(required):
            raise _schema_error(json_path(path, "required"), "must not contain duplicate keys")
        properties = schema.get("properties", {})
        if not isinstance(properties, dict) or any(not isinstance(key, str) for key in properties):
            raise _schema_error(json_path(path, "properties"), "must be an object with string keys")
        missing = [key for key in required if key not in properties]
        if missing:
            raise _schema_error(json_path(path, "required"), f"required key {missing[0]!r} has no property schema")
        for key, child in properties.items():
            validate_schema(child, json_path(json_path(path, "properties"), key))
        if "items" in schema:
            raise _schema_error(json_path(path, "items"), "is only valid when type is 'array'")
    elif kind == "array":
        if "required" in schema or "properties" in schema:
            bad = "required" if "required" in schema else "properties"
            raise _schema_error(json_path(path, bad), f"is only valid when type is 'object'")
        if "items" not in schema:
            raise _schema_error(json_path(path, "items"), "is required when type is 'array'")
        validate_schema(schema["items"], json_path(path, "items"))
    else:
        for keyword in ("required", "properties", "items"):
            if keyword in schema:
                raise _schema_error(json_path(path, keyword), f"is not valid when type is {kind!r}")


def _matches_type(value: Any, kind: str) -> bool:
    # In Python bool is a subclass of int; JSON booleans must never satisfy numbers.
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return value is None


def _actual_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, (float, Decimal)):
        return "number"
    return type(value).__name__


def validate(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Return every shape mismatch in document traversal order."""
    kind = schema["type"]
    if not _matches_type(value, kind):
        return [f"{path}: expected {kind}, got {_actual_type(value)}"]

    errors: list[str] = []
    if kind == "object":
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{json_path(path, key)}: missing required key")
        for key, child_schema in properties.items():
            if key in value:
                errors.extend(validate(value[key], child_schema, json_path(path, key)))
    elif kind == "array":
        for index, item in enumerate(value):
            errors.extend(validate(item, schema["items"], json_path(path, index)))
    return errors


def _reject_constant(token: str) -> None:
    raise ValueError(f"non-standard JSON constant {token!r}")


def _parse_float(token: str) -> Decimal:
    """Preserve decimal JSON numbers without binary-float overflow or rounding."""
    try:
        value = Decimal(token)
    except InvalidOperation as exc:
        raise ValueError(f"number {token!r} cannot be represented") from exc
    if not value.is_finite():
        raise ValueError(f"number {token!r} is not finite")
    return value


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _read_json(path: str, label: str) -> Any:
    try:
        with Path(path).open("r", encoding="utf-8") as stream:
            return json.load(
                stream,
                parse_constant=_reject_constant,
                parse_float=_parse_float,
                object_pairs_hook=_unique_object,
            )
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label}: malformed JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"{label}: cannot read file: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"{label}: malformed JSON: {exc}") from exc


def run(document_path: str, schema_path: str, stdout: TextIO, stderr: TextIO) -> int:
    try:
        schema = _read_json(schema_path, "schema")
        validate_schema(schema)
        document = _read_json(document_path, "document")
        errors = validate(document, schema)
    except RecursionError:
        print("error: input exceeds the supported nesting depth", file=stderr)
        return 2
    except (SchemaError, ValueError) as exc:
        print(f"error: {exc}", file=stderr)
        return 2

    if errors:
        for error in errors:
            print(error, file=stderr)
        return 1
    print(f"valid: {document_path}", file=stdout)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="json-shape-check",
        description="Validate JSON against a small documented shape schema (not JSON Schema).",
    )
    parser.add_argument("document", help="JSON document to check")
    parser.add_argument("--schema", required=True, help="JSON file containing the shape schema")
    args = parser.parse_args(argv)
    return run(args.document, args.schema, sys.stdout, sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
