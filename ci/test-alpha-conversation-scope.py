"""Offline tests for ALPHA's open conversation-scope contract."""
import importlib.util
import sys
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/conversation_policy.py"
SPEC = importlib.util.spec_from_file_location("alpha_conversation_policy", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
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

    def test_multimodal_creation_and_project_adaptation_are_in_scope(self):
        prompt = MODULE.CONVERSATION_SYSTEM_PROMPT.lower()
        for phrase in ("images, video, animation", "source code plus tests",
                       "active project's confirmed brief", "preserve continuity"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, prompt)

    def test_project_continuity_distinguishes_decisions_from_proposals(self):
        prompt = MODULE.CONVERSATION_SYSTEM_PROMPT.lower()
        self.assertIn("confirmed decisions", prompt)
        self.assertIn("suggestions, experiments, assumptions", prompt)
        self.assertIn("stable project identity", prompt)

    def test_cross_chat_memory_requires_authorized_retrieval_and_provenance(self):
        # Prompt prose is intentionally wrapped across lines; compare semantic
        # text after collapsing whitespace rather than requiring one source line.
        prompt = " ".join(MODULE.CONVERSATION_SYSTEM_PROMPT.lower().split())
        self.assertIn("earlier chats belonging to the same user", prompt)
        self.assertIn("authorized durable memory", prompt)
        self.assertIn("never invent memories", prompt)
        self.assertIn("explicit user decisions", prompt)

    def test_no_claim_of_unavailable_media_or_memory_capabilities(self):
        prompt = MODULE.CONVERSATION_SYSTEM_PROMPT.lower()
        self.assertIn("unless the relevant capability ran", prompt)
        self.assertIn("if cross-chat retrieval is unavailable or incomplete", prompt)


if __name__ == "__main__":
    unittest.main()
