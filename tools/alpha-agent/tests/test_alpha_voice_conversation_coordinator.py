from __future__ import annotations

import threading
import unittest

from alpha_voice_conversation_coordinator import (
    AlphaVoiceConversationCoordinator,
    AlphaVoiceConversationError,
)


def transcript(session="guardian-session", generation=3, text="Hola ALPHA", final=True):
    return {
        "type": "alpha.transcript",
        "session_id": session,
        "generation": generation,
        "text": text,
        "final": final,
        "audio_duration_ms": 900,
    }


class FakeAgent:
    def __init__(self, answer="Hola. Estoy aquí."):
        self.answer = answer
        self.calls = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.block = False

    def chat(self, message, model_id, *, use_memory=False):
        self.calls.append((message, model_id, use_memory))
        self.entered.set()
        if self.block:
            self.release.wait(2)
        return self.answer


class AlphaVoiceConversationCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.agent = FakeAgent()
        self.responses = []
        self.errors = []
        self.response_event = threading.Event()
        self.coordinator = AlphaVoiceConversationCoordinator(
            self.agent,
            lambda: "local-es-model",
            on_response=lambda answer, event: (
                self.responses.append((answer, event)),
                self.response_event.set(),
            ),
            on_error=lambda error, event: self.errors.append((error, event)),
            use_memory_provider=lambda: True,
        )
        self.coordinator.activate("guardian-session", 3)

    def tearDown(self):
        self.coordinator.close()

    def test_final_transcript_reaches_existing_agent_runtime(self):
        self.assertTrue(self.coordinator.on_transcript(transcript()))
        self.assertTrue(self.response_event.wait(1))
        self.assertEqual(self.agent.calls, [("Hola ALPHA", "local-es-model", True)])
        self.assertEqual(self.responses[0][0], "Hola. Estoy aquí.")
        self.assertEqual(self.errors, [])

    def test_partial_transcript_is_not_sent_to_dialogue(self):
        self.assertFalse(self.coordinator.on_transcript(transcript(final=False)))
        self.assertFalse(self.agent.entered.wait(0.1))
        self.assertEqual(self.agent.calls, [])

    def test_same_phrase_can_be_spoken_again_after_previous_turn_finishes(self):
        self.assertTrue(self.coordinator.on_transcript(transcript()))
        self.assertTrue(self.response_event.wait(1))
        self.assertEqual(len(self.agent.calls), 1)
        deadline = __import__("time").monotonic() + 1
        accepted = False
        while not accepted and __import__("time").monotonic() < deadline:
            accepted = self.coordinator.on_transcript(transcript())
            if not accepted:
                threading.Event().wait(0.01)
        self.assertTrue(accepted)
        while len(self.agent.calls) < 2 and __import__("time").monotonic() < deadline:
            threading.Event().wait(0.01)
        self.assertEqual(len(self.agent.calls), 2)

    def test_wrong_guardian_generation_is_ignored(self):
        self.assertFalse(self.coordinator.on_transcript(transcript(generation=4)))
        self.assertEqual(self.agent.calls, [])

    def test_revocation_suppresses_late_model_response(self):
        self.agent.block = True
        self.assertTrue(self.coordinator.on_transcript(transcript()))
        self.assertTrue(self.agent.entered.wait(1))
        self.coordinator.deactivate("guardian-session", 3)
        self.agent.release.set()
        self.assertFalse(self.response_event.wait(0.2))
        self.assertEqual(self.responses, [])

    def test_invalid_transcript_contract_fails_closed(self):
        event = transcript()
        event["generation"] = True
        with self.assertRaises(AlphaVoiceConversationError):
            self.coordinator.on_transcript(event)

    def test_tts_requires_explicit_positive_consent(self):
        spoken = []
        self.coordinator.close()
        self.response_event.clear()
        self.coordinator = AlphaVoiceConversationCoordinator(
            self.agent,
            lambda: "local-es-model",
            on_response=lambda answer, event: (
                self.responses.append((answer, event)),
                self.response_event.set(),
            ),
            speak=spoken.append,
            speak_requested_provider=lambda: False,
        )
        self.coordinator.activate("guardian-session", 3)
        self.assertTrue(self.coordinator.on_transcript(transcript()))
        self.assertTrue(self.response_event.wait(1))
        self.assertEqual(spoken, [])


    def test_response_callback_uses_injected_dispatcher(self):
        queued = []
        queued_event = threading.Event()
        delivered = []
        coordinator = AlphaVoiceConversationCoordinator(
            self.agent,
            lambda: "local-es-model",
            on_response=lambda answer, event: delivered.append(answer),
            callback_dispatcher=lambda callback: (queued.append(callback), queued_event.set()),
        )
        try:
            coordinator.activate("guardian-session", 3)
            self.assertTrue(coordinator.on_transcript(transcript()))
            self.assertTrue(queued_event.wait(1))
            self.assertEqual(delivered, [])
            queued.pop(0)()
            self.assertEqual(delivered, ["Hola. Estoy aquí."])
        finally:
            coordinator.close()

    def test_dispatched_response_is_suppressed_after_session_revocation(self):
        queued = []
        queued_event = threading.Event()
        delivered = []
        coordinator = AlphaVoiceConversationCoordinator(
            self.agent,
            lambda: "local-es-model",
            on_response=lambda answer, event: delivered.append(answer),
            callback_dispatcher=lambda callback: (queued.append(callback), queued_event.set()),
        )
        try:
            coordinator.activate("guardian-session", 3)
            self.assertTrue(coordinator.on_transcript(transcript()))
            self.assertTrue(queued_event.wait(1))
            coordinator.deactivate("guardian-session", 3)
            queued.pop(0)()
            self.assertEqual(delivered, [])
        finally:
            coordinator.close()


if __name__ == "__main__":
    unittest.main()
