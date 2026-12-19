import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from json_shape_check import SchemaError, json_path, main, run, validate, validate_schema


class SchemaValidationTests(unittest.TestCase):
    def test_rejects_non_object_schema(self):
        with self.assertRaisesRegex(SchemaError, r"\$schema: schema must be an object"):
            validate_schema([])

    def test_rejects_missing_or_unknown_type(self):
        for schema in ({}, {"type": "union"}):
            with self.subTest(schema=schema), self.assertRaisesRegex(SchemaError, r"\$schema.type: must be one of"):
                validate_schema(schema)

    def test_rejects_unknown_keyword_instead_of_claiming_json_schema_support(self):
        with self.assertRaisesRegex(SchemaError, "unsupported keyword 'minimum'"):
            validate_schema({"type": "number", "minimum": 1})

    def test_rejects_invalid_required_declaration(self):
        invalid_schemas = [
            {"type": "object", "required": "name"},
            {"type": "object", "required": [2]},
            {"type": "object", "required": ["x", "x"]},
            {"type": "object", "required": ["absent"]},
        ]
        for schema in invalid_schemas:
            with self.subTest(schema=schema), self.assertRaises(SchemaError):
                validate_schema(schema)

    def test_rejects_invalid_properties_and_nested_schemas(self):
        for schema in (
            {"type": "object", "properties": []},
            {"type": "object", "properties": {"x": {}}},
            {"type": "object", "items": {"type": "string"}},
            {"type": "array"},
            {"type": "array", "items": {"type": "string"}, "properties": {}},
            {"type": "string", "items": {"type": "string"}},
        ):
            with self.subTest(schema=schema), self.assertRaises(SchemaError):
                validate_schema(schema)

    def test_nested_schema_validates(self):
        validate_schema({
            "type": "object",
            "required": ["items"],
            "properties": {
                "items": {"type": "array", "items": {
                    "type": "object", "properties": {"value": {"type": "number"}}
                }}
            },
        })


class ValueValidationTests(unittest.TestCase):
    def test_nested_valid_document(self):
        schema = {
            "type": "object", "required": ["user", "scores"],
            "properties": {
                "user": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}},
                "scores": {"type": "array", "items": {"type": "number"}},
            },
        }
        validate_schema(schema)
        self.assertEqual([], validate({"user": {"name": "Lee", "extra": True}, "scores": [1, 2.5]}, schema))

    def test_reports_all_missing_and_mistyped_paths(self):
        schema = {
            "type": "object", "required": ["title"],
            "properties": {
                "title": {"type": "string"},
                "rows": {"type": "array", "items": {
                    "type": "object", "required": ["qty"], "properties": {"qty": {"type": "integer"}}
                }},
            },
        }
        self.assertEqual(
            ["$.title: missing required key", "$.rows[0].qty: expected integer, got string", "$.rows[1].qty: missing required key"],
            validate({"rows": [{"qty": "many"}, {}]}, schema),
        )

    def test_boolean_is_neither_number_nor_integer(self):
        for kind in ("number", "integer"):
            with self.subTest(kind=kind):
                self.assertEqual([f"$: expected {kind}, got boolean"], validate(True, {"type": kind}))

    def test_integer_and_number_distinctions(self):
        self.assertEqual([], validate(4, {"type": "integer"}))
        self.assertEqual([], validate(4.25, {"type": "number"}))
        self.assertEqual(["$: expected integer, got number"], validate(4.0, {"type": "integer"}))

    def test_scalar_types_and_null(self):
        valid = [("string", ""), ("boolean", False), ("null", None), ("array", []), ("object", {})]
        for kind, value in valid:
            with self.subTest(kind=kind):
                self.assertEqual([], validate(value, {"type": kind, **({"items": {"type": "null"}} if kind == "array" else {})}))

    def test_type_mismatch_at_root(self):
        self.assertEqual(["$: expected object, got array"], validate([], {"type": "object"}))

    def test_empty_containers_and_allowed_extra_keys(self):
        self.assertEqual([], validate({}, {"type": "object"}))
        self.assertEqual([], validate([], {"type": "array", "items": {"type": "string"}}))
        self.assertEqual([], validate({"known": "yes", "extra": 3}, {
            "type": "object", "properties": {"known": {"type": "string"}}
        }))

    def test_property_path_escapes_unusual_keys(self):
        schema = {"type": "object", "properties": {"first name": {"type": "string"}, "a'b": {"type": "boolean"}}}
        self.assertEqual(
            ["$[\"first name\"]: expected string, got integer", "$[\"a'b\"]: expected boolean, got null"],
            validate({"first name": 8, "a'b": None}, schema),
        )
        self.assertEqual('$["a.b"]', json_path("$", "a.b"))

    def test_property_path_escapes_lone_surrogate_for_terminal_output(self):
        key = "\ud800"
        schema = {"type": "object", "properties": {key: {"type": "string"}}}
        self.assertEqual(
            ['$["\\ud800"]: expected string, got integer'],
            validate({key: 1}, schema),
        )

    def test_json_decimal_is_preserved_as_number(self):
        from json_shape_check import _read_json

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "number.json"
            path.write_text("1e999", encoding="utf-8")
            self.assertEqual([], validate(_read_json(str(path), "document"), {"type": "number"}))


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.schema = self.root / "schema.json"
        self.document = self.root / "document.json"
        self.schema.write_text('{"type":"object","required":["ok"],"properties":{"ok":{"type":"boolean"}}}', encoding="utf-8")
        self.document.write_text('{"ok":true}', encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self):
        out, err = io.StringIO(), io.StringIO()
        code = run(str(self.document), str(self.schema), out, err)
        return code, out.getvalue(), err.getvalue()

    def test_cli_success(self):
        self.assertEqual((0, f"valid: {self.document}\n", ""), self.invoke())

    def test_shape_failure_exit_one_and_stderr(self):
        self.document.write_text('{"ok":"yes"}', encoding="utf-8")
        code, out, err = self.invoke()
        self.assertEqual(1, code)
        self.assertEqual("", out)
        self.assertEqual("$.ok: expected boolean, got string\n", err)

    def test_excessive_nesting_returns_clean_error(self):
        depth = 2000
        self.schema.write_text('{"type":"array","items":' * depth + '{"type":"number"}' + '}' * depth, encoding="utf-8")
        self.document.write_text("[" * depth + "0" + "]" * depth, encoding="utf-8")
        code, out, err = self.invoke()
        self.assertEqual(2, code)
        self.assertEqual("", out)
        self.assertEqual("error: input exceeds the supported nesting depth\n", err)

    def test_malformed_document_has_line_and_column(self):
        self.document.write_text('{\n  "ok": true,\n}', encoding="utf-8")
        code, out, err = self.invoke()
        self.assertEqual(2, code)
        self.assertEqual("", out)
        self.assertIn("document: malformed JSON at line 2, column", err)

    def test_malformed_schema_fails_closed(self):
        self.schema.write_text('{oops', encoding="utf-8")
        code, _, err = self.invoke()
        self.assertEqual(2, code)
        self.assertIn("schema: malformed JSON", err)

    def test_rejects_nonstandard_constant_and_duplicate_keys(self):
        for text, expected in (("{\"ok\": NaN}", "non-standard JSON constant 'NaN'"),
                               ('{"ok": true, "ok": false}', "duplicate object key 'ok'")):
            with self.subTest(text=text):
                self.document.write_text(text, encoding="utf-8")
                code, _, err = self.invoke()
                self.assertEqual(2, code)
                self.assertIn(expected, err)

    def test_invalid_schema_shape_exit_two(self):
        self.schema.write_text('{"type":"object","minimum":1}', encoding="utf-8")
        code, _, err = self.invoke()
        self.assertEqual(2, code)
        self.assertIn("unsupported keyword 'minimum'", err)

    def test_unreadable_path_has_clear_error(self):
        out, error = io.StringIO(), io.StringIO()
        code = run(str(self.document), str(self.root / "missing-schema.json"), out, error)
        self.assertEqual(2, code)
        self.assertIn("schema: cannot read file", error.getvalue())

    def test_main_parses_arguments(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(self.document), "--schema", str(self.schema)])
        self.assertEqual(0, code)
        self.assertIn("valid:", out.getvalue())
        self.assertEqual("", err.getvalue())


if __name__ == "__main__":
    unittest.main()
