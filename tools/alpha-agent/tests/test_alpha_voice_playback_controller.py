import threading
import time
import unittest

from audio_output_pump import AudioOutputPump
from tts_contract import AudioChunk
from guardian_event_adapter import GuardianEventType, VerifiedGuardianEvent
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from alpha_voice_playback_controller import (
    AlphaVoicePlaybackController, VoicePlaybackError, VoicePlaybackState,
)


class FakeSession:
    def __init__(self, session_id="s-1"):
        self.session_id = session_id
        self.closed = False
        self.started = threading.Event()
    def __iter__(self):
        self.started.set()
        yield AudioChunk(self.session_id, 0, b"\x00\x00", True)
    def close(self):
        self.closed = True
    def revoke(self):
        self.close()
        return True


class FakeSink:
    def __init__(self):
        self.aborted = False
        self.writes = []
    def write(self, payload):
        self.writes.append(payload)
    def drain(self):
        pass
    def abort(self):
        self.aborted = True


class BlockingSink(FakeSink):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()
    def write(self, payload):
        self.entered.set()
        self.release.wait(2)
        if self.aborted:
            raise RuntimeError("aborted")
        super().write(payload)
    def abort(self):
        self.aborted = True
        self.release.set()


class ControllerTests(unittest.TestCase):
    def test_playback_runs_off_caller_thread_and_reports_completion(self):
        states, completed = [], []
        controller = AlphaVoicePlaybackController(
            on_state=states.append, on_complete=completed.append)
        session, sink = FakeSession(), FakeSink()
        pump = AudioOutputPump(sink, lambda _sid: True)
        caller = threading.get_ident()
        controller.start(session, pump)
        thread = controller._thread
        thread.join(1)
        self.assertEqual(controller.state, VoicePlaybackState.COMPLETED)
        self.assertEqual(len(completed), 1)
        self.assertNotEqual(thread.ident, caller)
        self.assertEqual(sink.writes, [b"\x00\x00"])

    def test_stop_aborts_sink_and_closes_session(self):
        controller = AlphaVoicePlaybackController()
        session, sink = FakeSession(), BlockingSink()
        controller.start(session, AudioOutputPump(sink, lambda _sid: True))
        self.assertTrue(sink.entered.wait(1))
        self.assertTrue(controller.stop())
        controller._thread.join(1)
        self.assertTrue(sink.aborted)
        self.assertTrue(session.closed)
        self.assertEqual(controller.state, VoicePlaybackState.STOPPED)

    def test_rejects_second_active_session(self):
        controller = AlphaVoicePlaybackController()
        session, sink = FakeSession(), BlockingSink()
        controller.start(session, AudioOutputPump(sink, lambda _sid: True))
        self.assertTrue(sink.entered.wait(1))
        with self.assertRaises(VoicePlaybackError):
            controller.start(FakeSession("s-2"), AudioOutputPump(FakeSink(), lambda _sid: True))
        controller.close()
        controller._thread.join(1)

    def test_close_is_idempotent_and_prevents_restart(self):
        controller = AlphaVoicePlaybackController()
        controller.close()
        controller.close()
        self.assertEqual(controller.state, VoicePlaybackState.CLOSED)
        with self.assertRaises(VoicePlaybackError):
            controller.start(FakeSession(), AudioOutputPump(FakeSink(), lambda _sid: True))

    def test_callback_exception_does_not_break_playback(self):
        controller = AlphaVoicePlaybackController(
            on_state=lambda _state: (_ for _ in ()).throw(RuntimeError("UI gone")))
        session = FakeSession()
        controller.start(session, AudioOutputPump(FakeSink(), lambda _sid: True))
        controller._thread.join(1)
        self.assertEqual(controller.state, VoicePlaybackState.COMPLETED)


    def test_verified_guardian_revocation_aborts_playback_and_unregisters(self):
        registry = GuardianTTSRevocationRegistry()
        controller = AlphaVoicePlaybackController(revocation_registry=registry)
        session, sink = FakeSession("guardian-session"), BlockingSink()
        registry.register(session.session_id, session)
        controller.start(session, AudioOutputPump(sink, lambda _sid: True))
        self.assertTrue(sink.entered.wait(1))
        self.assertEqual(registry.registered_sessions, ("guardian-session",))
        event = VerifiedGuardianEvent(
            "guardian-daemon", 1, 1, 1000,
            GuardianEventType.CONSENT_REVOKED, "guardian-session")
        revoked = registry.handle_verified_event(event)
        controller._thread.join(1)
        self.assertEqual(revoked, ("guardian-session", "guardian-session"))
        self.assertTrue(sink.aborted)
        self.assertTrue(session.closed)
        self.assertEqual(registry.registered_sessions, ())
        self.assertEqual(controller.state, VoicePlaybackState.STOPPED)

    def test_registry_registration_failure_prevents_playback(self):
        class RejectingRegistry:
            def register(self, _session_id, _worker):
                raise RuntimeError("registry unavailable")
        controller = AlphaVoicePlaybackController(revocation_registry=RejectingRegistry())
        with self.assertRaisesRegex(RuntimeError, "registry unavailable"):
            controller.start(FakeSession(), AudioOutputPump(FakeSink(), lambda _sid: True))
        self.assertEqual(controller.state, VoicePlaybackState.IDLE)
        self.assertIsNone(controller._thread)


if __name__ == "__main__":
    unittest.main()
