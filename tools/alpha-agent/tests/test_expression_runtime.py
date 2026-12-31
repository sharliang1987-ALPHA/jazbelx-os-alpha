import unittest

from alpha_expression_runtime import AlphaExpressionRuntime, PlanRejected, RuntimeState


class ExpressionRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.authorized = True
        self.runtime = AlphaExpressionRuntime(
            lambda plan: self.authorized,
            clock_ms=lambda: self.now,
            max_plan_lifetime_ms=5000,
        )
        self.runtime.transition(RuntimeState.INITIALIZING)
        self.runtime.transition(RuntimeState.READY)

    def plan(self, **changes):
        value = {
            "schema_version": "0.1",
            "plan_id": "plan-1",
            "turn_id": "turn-1",
            "created_monotonic_ms": self.now,
            "expires_monotonic_ms": self.now + 1000,
            "mode": "thinking",
        }
        value.update(changes)
        return value

    def test_accepts_authorized_plan_and_updates_state(self):
        accepted = self.runtime.accept(self.plan())
        self.assertEqual(accepted.plan_id, "plan-1")
        self.assertEqual(self.runtime.state, RuntimeState.THINKING)

    def test_guardian_denial_fails_closed(self):
        self.authorized = False
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan())
        self.assertEqual(self.runtime.state, RuntimeState.READY)

    def test_guardian_exception_fails_closed(self):
        runtime = AlphaExpressionRuntime(
            lambda plan: (_ for _ in ()).throw(RuntimeError("guardian offline")),
            clock_ms=lambda: self.now,
        )
        runtime.transition(RuntimeState.INITIALIZING)
        runtime.transition(RuntimeState.READY)
        with self.assertRaises(PlanRejected):
            runtime.accept(self.plan())

    def test_expired_and_overlong_plans_are_rejected(self):
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan(expires_monotonic_ms=self.now))
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan(expires_monotonic_ms=self.now + 5001))

    def test_speaking_requires_valid_ordered_visemes(self):
        speech = {"audio_session_id": "audio-1", "visemes": [
            {"at_ms": 0, "value": "sil"}, {"at_ms": 40, "value": "aa"}
        ]}
        accepted = self.runtime.accept(self.plan(mode="speaking", speech=speech))
        self.assertEqual(accepted.mode, "speaking")
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan(
                plan_id="plan-2", mode="speaking",
                speech={"audio_session_id": "audio-2", "visemes": [
                    {"at_ms": 40, "value": "aa"}, {"at_ms": 20, "value": "E"}
                ]},
            ))

    def test_non_speaking_rejects_speech(self):
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan(speech={"audio_session_id": "audio-1"}))

    def test_duplicate_and_stale_plans_are_rejected(self):
        self.runtime.accept(self.plan())
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan())
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan(plan_id="older", created_monotonic_ms=900))

    def test_cancel_is_idempotent_and_blocks_reuse(self):
        self.runtime.accept(self.plan())
        self.assertTrue(self.runtime.cancel("plan-1"))
        self.assertFalse(self.runtime.cancel("plan-1"))
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan())

    def test_expiry_clears_active_plan(self):
        self.runtime.accept(self.plan())
        self.now += 1000
        self.assertEqual(self.runtime.expire(), ("plan-1",))
        self.assertEqual(self.runtime.state, RuntimeState.READY)

    def test_audio_session_cancellation_removes_only_matching_speech(self):
        self.runtime.accept(self.plan(
            mode="speaking",
            speech={"audio_session_id": "audio-a", "visemes": []},
        ))
        self.runtime.accept(self.plan(
            plan_id="plan-2", turn_id="turn-2",
            mode="speaking",
            speech={"audio_session_id": "audio-b", "visemes": []},
        ))
        removed = self.runtime.cancel_audio_session("audio-a")
        self.assertEqual(removed, ("plan-1",))
        self.assertEqual([p.plan_id for p in self.runtime.active_plans], ["plan-2"])

    def test_audio_session_failure_degrades_and_cancels_bound_plan(self):
        self.runtime.accept(self.plan(
            mode="speaking",
            speech={"audio_session_id": "audio-fail", "visemes": []},
        ))
        self.runtime.cancel_audio_session("audio-fail", degraded=True)
        self.assertEqual(self.runtime.active_plans, ())
        self.assertEqual(self.runtime.state, RuntimeState.DEGRADED)

    def test_stop_plan_clears_all_plans_and_is_not_retained(self):
        self.runtime.accept(self.plan())
        self.runtime.accept(self.plan(
            plan_id="stop-1", turn_id="turn-2", mode="stop",
        ))
        self.assertEqual(self.runtime.state, RuntimeState.STOPPED)
        self.assertEqual(self.runtime.active_plans, ())
        with self.assertRaises(PlanRejected):
            self.runtime.accept(self.plan(plan_id="plan-after-stop"))

    def test_illegal_lifecycle_transition_is_rejected(self):
        with self.assertRaises(PlanRejected):
            self.runtime.transition(RuntimeState.INITIALIZING)


if __name__ == "__main__":
    unittest.main()
