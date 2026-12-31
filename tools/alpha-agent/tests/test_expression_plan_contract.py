import json
import unittest
from pathlib import Path


SCHEMA_PATH = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "3d"
    / "schemas"
    / "alpha-expression-plan-v0.1.schema.json"
)


class ExpressionPlanContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_schema_is_closed_and_versioned(self):
        self.assertEqual(self.schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(self.schema["properties"]["schema_version"]["const"], "0.1")
        self.assertFalse(self.schema["additionalProperties"])

    def test_plan_requires_identity_and_monotonic_expiry_fields(self):
        required = set(self.schema["required"])
        self.assertTrue({
            "schema_version",
            "plan_id",
            "turn_id",
            "created_monotonic_ms",
            "expires_monotonic_ms",
            "mode",
        }.issubset(required))

    def test_modes_and_emotions_are_bounded(self):
        self.assertEqual(
            set(self.schema["properties"]["mode"]["enum"]),
            {"idle", "listening", "speaking", "thinking", "degraded", "stop"},
        )
        self.assertEqual(
            set(self.schema["properties"]["emotion"]["enum"]),
            {"neutral", "warm", "focused", "concerned", "curious", "joyful", "surprised"},
        )

    def test_viseme_payload_is_bounded(self):
        speech = self.schema["properties"]["speech"]
        self.assertFalse(speech["additionalProperties"])
        self.assertEqual(speech["properties"]["visemes"]["maxItems"], 2048)

    def test_speaking_requires_speech_payload(self):
        rules = self.schema["allOf"]
        speaking = next(
            rule for rule in rules
            if rule["if"]["properties"]["mode"]["const"] == "speaking"
        )
        self.assertIn("speech", speaking["then"]["required"])

    def test_non_speaking_modes_reject_speech_payload(self):
        rule = next(
            rule for rule in self.schema["allOf"]
            if "enum" in rule["if"]["properties"]["mode"]
        )
        self.assertEqual(rule["then"]["not"]["required"], ["speech"])


if __name__ == "__main__":
    unittest.main()
