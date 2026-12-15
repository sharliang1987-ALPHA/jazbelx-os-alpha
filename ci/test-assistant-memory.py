#!/usr/bin/env python3
"""Offline tests for ALPHA desktop's local conversation history."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/assistant_memory.py"
spec = importlib.util.spec_from_file_location("alpha_assistant_memory", SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ConversationMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.memory = module.ConversationMemory(Path(self.temp.name) / "alpha.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_conversation_and_messages_survive_reopen(self):
        conversation_id = self.memory.new_conversation()
        self.memory.append(conversation_id, "user", "Hola Alpha")
        self.memory.append(conversation_id, "assistant", "Estoy aquí.")
        reopened = module.ConversationMemory(Path(self.temp.name) / "alpha.sqlite3")
        loaded_id, history = reopened.latest_or_create()
        self.assertEqual(loaded_id, conversation_id)
        self.assertEqual([item["role"] for item in history], ["user", "assistant"])
        self.assertEqual(history[-1]["content"], "Estoy aquí.")

    def test_new_conversation_does_not_delete_previous_history(self):
        first = self.memory.new_conversation()
        self.memory.append(first, "user", "Conservar esto")
        second = self.memory.new_conversation()
        self.assertNotEqual(first, second)
        self.assertEqual(self.memory.latest_or_create()[0], second)

    def test_rejects_invalid_role_and_oversized_message(self):
        conversation_id = self.memory.new_conversation()
        with self.assertRaises(ValueError):
            self.memory.append(conversation_id, "system", "not allowed")
        with self.assertRaises(ValueError):
            self.memory.append(conversation_id, "user", "x" * 100001)

    def test_database_is_private_on_posix(self):
        import os
        if os.name == "posix":
            self.assertEqual(self.memory.database.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.memory.database.parent.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main(verbosity=2)
