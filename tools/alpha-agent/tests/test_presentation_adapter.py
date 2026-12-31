import unittest

from alpha_expression_runtime import AlphaExpressionRuntime, RuntimeState
from alpha_presentation_adapter import (
    AlphaPresentationAdapter, PresentationError, VisemeEvent,
)


class FakeRenderer:
    def __init__(self):
        self.commands = []
        self.neutralizations = []
        self.accept = True
        self.raise_on_submit = False

    def submit(self, command):
        if self.raise_on_submit:
            raise RuntimeError("renderer offline")
        self.commands.append(command)
        return self.accept

    def neutralize(self, reason):
        self.neutralizations.append(reason)


class PresentationAdapterTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.runtime = AlphaExpressionRuntime(
            lambda plan: True,
            clock_ms=lambda: self.now,
            max_plan_lifetime_ms=5000,
        )
        self.runtime.transition(RuntimeState.INITIALIZING)
        self.runtime.transition(RuntimeState.READY)
        self.renderer = FakeRenderer()
        self.adapter = AlphaPresentationAdapter(
            self.runtime, self.renderer, clock_ms=lambda: self.now,
        )

    def plan(self, **changes):
        value = {
            "schema_version": "0.1",
            "plan_id": "plan-1",
            "turn_id": "turn-1",
            "created_monotonic_ms": self.now,
            "expires_monotonic_ms": self.now + 1000,
            "mode": "thinking",
            "emotion": "focused",
            "gaze": "display",
            "gesture": "none",
        }
        value.update(changes)
        return value

    def test_present_emits_only_bounded_symbolic_command(self):
        self.runtime.accept(self.plan())
        command = self.adapter.present("plan-1")
        self.assertEqual(command.plan_id, "plan-1")
        self.assertEqual(command.mode, "thinking")
        self.assertEqual(command.emotion, "focused")
        self.assertEqual(command.gaze, "display")
        self.assertEqual(command.visemes, ())
        self.assertEqual(self.renderer.commands, [command])

    def test_speaking_plan_is_converted_to_immutable_viseme_events(self):
        self.runtime.accept(self.plan(
            mode="speaking",
            speech={
                "audio_session_id": "audio-7",
                "visemes": [
                    {"at_ms": 0, "value": "sil"},
                    {"at_ms": 80, "value": "aa"},
                ],
            },
        ))
        command = self.adapter.present("plan-1")
        self.assertEqual(command.audio_session_id, "audio-7")
        self.assertEqual(command.visemes, (VisemeEvent(0, "sil"), VisemeEvent(80, "aa")))
        self.assertIsInstance(command.visemes, tuple)

    def test_expired_plan_is_not_submitted(self):
        self.runtime.accept(self.plan())
        self.now += 1000
        with self.assertRaises(PresentationError):
            self.adapter.present("plan-1")
        self.assertEqual(self.renderer.commands, [])
        self.assertEqual(self.runtime.state, RuntimeState.READY)

    def test_cancelled_plan_is_not_submitted(self):
        self.runtime.accept(self.plan())
        self.runtime.cancel("plan-1")
        with self.assertRaises(PresentationError):
            self.adapter.present("plan-1")
        self.assertEqual(self.renderer.commands, [])

    def test_renderer_rejection_degrades_runtime_and_neutralizes(self):
        self.runtime.accept(self.plan())
        self.renderer.accept = False
        with self.assertRaises(PresentationError):
            self.adapter.present("plan-1")
        self.assertEqual(self.runtime.state, RuntimeState.DEGRADED)
        self.assertEqual(self.renderer.neutralizations, ["presentation_failure"])

    def test_renderer_exception_fails_closed(self):
        self.runtime.accept(self.plan())
        self.renderer.raise_on_submit = True
        with self.assertRaises(PresentationError):
            self.adapter.present("plan-1")
        self.assertEqual(self.runtime.state, RuntimeState.DEGRADED)
        self.assertEqual(self.renderer.neutralizations, ["presentation_failure"])

    def test_mutated_nested_payload_is_revalidated_before_dispatch(self):
        accepted = self.runtime.accept(self.plan(
            mode="speaking",
            speech={
                "audio_session_id": "audio-8",
                "visemes": [{"at_ms": 0, "value": "sil"}],
            },
        ))
        accepted.payload["speech"]["visemes"][0]["value"] = "UNAPPROVED"
        with self.assertRaises(PresentationError):
            self.adapter.present("plan-1")
        self.assertEqual(self.renderer.commands, [])
        self.assertEqual(self.runtime.state, RuntimeState.DEGRADED)
        self.assertEqual(self.renderer.neutralizations, ["presentation_failure"])

    def test_manual_neutralize_does_not_change_dialogue_runtime(self):
        self.adapter.neutralize("user_pause")
        self.assertEqual(self.runtime.state, RuntimeState.READY)
        self.assertEqual(self.renderer.neutralizations, ["user_pause"])


if __name__ == "__main__":
    unittest.main()
