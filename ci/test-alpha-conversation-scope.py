"""Offline tests for ALPHA's open conversation-scope contract."""
import importlib.util
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/conversation_policy.py"
SPEC = importlib.util.spec_from_file_location("alpha_conversation_policy", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


class ConversationScopeTests(unittest.TestCase):
    def test_sensitive_subjects_are_explicitly_in_scope(self):
        prompt = MODULE.CONVERSATION_SYSTEM_PROMPT.lower()
        for subject in ("political", "religious", "philosophical", "sexual",
                        "medical", "historical", "scientific", "technical",
                        "economic", "personal"):
            with self.subTest(subject=subject):
                self.assertIn(subject, prompt)

    def test_no_blanket_topic_refusal(self):
        prompt = MODULE.CONVERSATION_SYSTEM_PROMPT.lower()
        self.assertIn("do not impose a blanket topic blacklist", prompt)
        self.assertIn("do not refuse", prompt)
        self.assertIn("solely because of its topic", prompt)

    def test_narrow_boundary_preserves_safe_discussion(self):
        prompt = MODULE.CONVERSATION_SYSTEM_PROMPT.lower()
        self.assertIn("preserve and answer the safe portion", prompt)
        self.assertIn("limit only the specific operational assistance", prompt)
        self.assertIn("do not confuse a refusal", prompt)

    def test_discussion_does_not_grant_execution_authority(self):
        prompt = MODULE.CONVERSATION_SYSTEM_PROMPT.lower()
        self.assertIn("a conversation is not an authorization", prompt)
        self.assertIn("separate capability, permission", prompt)
        self.assertIn("do not bypass", prompt)


if __name__ == "__main__":
    unittest.main()
