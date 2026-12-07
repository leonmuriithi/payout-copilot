import unittest

from app.agent.schema import validate

SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["FLAGGED", "PAID"]},
        "limit": {"type": "integer", "minimum": 1, "maximum": 25},
        "min_usd": {"type": "number"},
        "flagged_only": {"type": "boolean"},
        "name": {"type": "string", "maxLength": 5},
    },
    "required": ["limit"],
    "additionalProperties": False,
}


class SchemaTests(unittest.TestCase):
    def test_valid_input(self):
        self.assertEqual(validate({"limit": 5, "status": "PAID", "min_usd": 3.5, "flagged_only": True}, SCHEMA), [])

    def test_missing_required(self):
        self.assertIn("missing required field 'limit'", validate({}, SCHEMA))

    def test_unexpected_field(self):
        self.assertTrue(any("unexpected" in e for e in validate({"limit": 1, "evil": 1}, SCHEMA)))

    def test_type_checks_reject_bools_as_numbers(self):
        self.assertTrue(validate({"limit": True}, SCHEMA))
        self.assertTrue(validate({"limit": 1, "min_usd": False}, SCHEMA))
        self.assertTrue(validate({"limit": "5"}, SCHEMA))

    def test_enum_and_bounds(self):
        self.assertTrue(validate({"limit": 1, "status": "NOPE"}, SCHEMA))
        self.assertTrue(validate({"limit": 0}, SCHEMA))
        self.assertTrue(validate({"limit": 26}, SCHEMA))
        self.assertTrue(validate({"limit": 1, "name": "toolong"}, SCHEMA))

    def test_non_object_arguments(self):
        self.assertEqual(validate("limit=5", SCHEMA), ["arguments must be a JSON object"])


if __name__ == "__main__":
    unittest.main()
