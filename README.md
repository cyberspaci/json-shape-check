# json-shape-check

A tiny, dependency-free Python 3 command-line tool for checking JSON files against a deliberately limited shape description. It reports all detected mismatches with JSONPath-like locations and returns useful exit codes.

**This is not JSON Schema and does not claim compliance with any JSON Schema draft.** The small language below is intentionally its own format.

## Run it

Requires Python 3.10 or newer. No packages or network access are needed.

```sh
chmod +x json-shape-check
./json-shape-check examples/person.json --schema examples/person.shape.json
# valid: examples/person.json
```

Or run it without changing executable permissions:

```sh
python3 json_shape_check.py examples/person.json --schema examples/person.shape.json
```

Arguments are a document path and a required `--schema` path. The CLI writes success to stdout and errors to stderr:

- `0`: document matches
- `1`: document does not match the shape
- `2`: invalid schema, malformed/unreadable input, or command-line usage error

## Supported shape language

Each schema node is a JSON object with a required `type`, chosen from `object`, `array`, `string`, `number`, `integer`, `boolean`, or `null`.

- An `object` may have `required` (a list of property names) and `properties` (a map from property names to schemas). Required names must also be declared in `properties`. Other document keys are allowed and ignored.
- An `array` must have `items`, one schema applied to every element.
- Scalar types have no extra keywords. `number` accepts JSON integers and decimals; decimal values are parsed without binary-float rounding. `integer` accepts only JSON integers. Booleans are not numbers or integers.
- Nested objects and arrays are supported.
- Unknown keywords and malformed schema descriptions are rejected, rather than silently ignored.

Example schema:

```json
{
  "type": "object",
  "required": ["name", "active", "addresses"],
  "properties": {
    "name": {"type": "string"},
    "active": {"type": "boolean"},
    "addresses": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["city"],
        "properties": {"city": {"type": "string"}}
      }
    }
  }
}
```

A mismatch might be reported as `$.addresses[1].city: expected string, got integer` or `$.active: expected boolean, got string`. Simple identifier keys use dot notation; other keys use bracketed JSON-string notation, e.g. `$["first name"]`.

## Deliberate limits

There are no unions, enums, numeric/string constraints, patterns, tuple schemas, conditional rules, references, formats, or rules for rejecting additional object properties. There is no automatic schema generation or repair. Inputs deeper than Python's supported recursion depth are rejected with exit code `2`; the tool does not stream large files or impose a configurable size limit. Use a JSON Schema validator if you need the JSON Schema standard or its broader feature set.

## Tests

Run the offline standard-library tests from this directory:

```sh
python3 -m unittest discover -s tests -v
```

The tests use temporary files only and require no third-party dependencies.
