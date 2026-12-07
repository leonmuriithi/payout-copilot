"""Tiny JSON-Schema subset validator for tool inputs (no external dependency).

Supports: object properties, required, additionalProperties=false, and per-field
type (string/integer/number/boolean), enum, minimum, maximum, maxLength.
The model is untrusted input, so tool arguments are validated before any handler runs.
"""


def _type_ok(value, expected):
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    return False


def validate(args, schema):
    """Return a list of human-readable errors (empty list means valid)."""
    if not isinstance(args, dict):
        return ["arguments must be a JSON object"]
    errors = []
    props = schema.get("properties", {})

    for name in schema.get("required", []):
        if name not in args:
            errors.append(f"missing required field '{name}'")

    if schema.get("additionalProperties") is False:
        for name in args:
            if name not in props:
                errors.append(f"unexpected field '{name}'")

    for name, value in args.items():
        spec = props.get(name)
        if spec is None:
            continue
        if not _type_ok(value, spec.get("type")):
            errors.append(f"field '{name}' must be of type {spec.get('type')}")
            continue
        if "enum" in spec and value not in spec["enum"]:
            errors.append(f"field '{name}' must be one of {spec['enum']}")
        if "minimum" in spec and value < spec["minimum"]:
            errors.append(f"field '{name}' must be >= {spec['minimum']}")
        if "maximum" in spec and value > spec["maximum"]:
            errors.append(f"field '{name}' must be <= {spec['maximum']}")
        if "maxLength" in spec and isinstance(value, str) and len(value) > spec["maxLength"]:
            errors.append(f"field '{name}' is longer than {spec['maxLength']} characters")
    return errors
