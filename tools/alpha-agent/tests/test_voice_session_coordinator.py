import unittest
from audio_session_clock import AudioSessionState
from guardian_event_adapter import VerifiedGuardianEvent
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot, VoiceAuthorizationError
from tts_contract import AudioChunk, SynthesisRequest
from voice_session_coordinator import VoiceSessionCoordinator, VoiceSessionError, VoiceSessionState


class FakeWorker:
    def __init__(self, chunks=None):
        self.chunks = chunks
        self.revoked = False
        self.cancelled = False
    def synthesize(self, request, provider_id):
        values = self.chunks if self.chunks is not None else [
            AudioChunk(request.request_id, 0, b"pcm-1"),
            AudioChunk(request.request_id, 1, b"pcm-final", True),
        ]
        return iter(values)
    def cancel_current(self):
        self.cancelled = True
        return True
    def revoke(self):
        self.revoked = True
        self.cancelled = True
        return True


class VoiceSessionCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.now = 5000
        self.snapshot = GuardianVoiceSnapshot(True, True, True, True, True, True,
                                              True, True, 4900, 1)
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now, max_snapshot_age_ms=500)
        self.registry = GuardianTTSRevocationRegistry()
        self.workers = []
        def factory():
            worker = FakeWorker()
            self.workers.append(worker)
            return worker
        self.coordinator = VoiceSessionCoordinator(
            self.gate, self.registry, factory, lambda: self.snapshot, clock_ms=lambda: self.now)

    def request(self, name="session-1"):
        return SynthesisRequest(name, "Hola, Shar.")

    def test_authorized_session_streams_and_completes(self):
        session = self.coordinator.start(self.request(), "piper-tts", self.snapshot)
        self.assertEqual(self.coordinator.active_sessions, ("session-1",))
        chunks = list(session)
        self.assertEqual([chunk.sequence for chunk in chunks], [0, 1])
        self.assertEqual(session.state, VoiceSessionState.COMPLETED)
        self.assertEqual(session.audio_state, AudioSessionState.COMPLETED)
        self.assertEqual(self.coordinator.active_sessions, ())
        self.assertEqual(self.registry.registered_sessions, ())

    def test_denied_snapshot_never_creates_worker(self):
        denied = GuardianVoiceSnapshot(True, False, True, True, True, True,
                                       True, True, 4900, 1)
        with self.assertRaises(VoiceAuthorizationError):
            self.coordinator.start(self.request(), "piper-tts", denied)
        self.assertEqual(self.workers, [])

    def test_snapshot_is_rechecked_before_each_audio_chunk(self):
        session = self.coordinator.start(self.request(), "piper-tts", self.snapshot)
        self.assertEqual(next(session).sequence, 0)
        self.now = 6000
        with self.assertRaises(VoiceAuthorizationError):
            next(session)
        self.assertEqual(session.state, VoiceSessionState.FAILED)
        self.assertTrue(self.workers[0].cancelled)
        self.assertEqual(self.coordinator.active_sessions, ())

    def test_guardian_revocation_stops_session_and_latches_worker(self):
        session = self.coordinator.start(self.request(), "piper-tts", self.snapshot)
        event = VerifiedGuardianEvent("guardian-daemon", 1, 2, 5000, "consent_revoked", "session-1")
        self.assertEqual(self.registry.handle_verified_event(event), ("session-1",))
        self.assertEqual(session.state, VoiceSessionState.REVOKED)
        self.assertTrue(self.workers[0].revoked)
        self.assertEqual(self.coordinator.active_sessions, ())
        with self.assertRaises(StopIteration):
            next(session)

    def test_manual_close_cancels_and_unregisters(self):
        session = self.coordinator.start(self.request(), "piper-tts", self.snapshot)
        session.close()
        self.assertEqual(session.state, VoiceSessionState.STOPPED)
        self.assertTrue(self.workers[0].cancelled)
        self.assertEqual(self.registry.registered_sessions, ())

    def test_duplicate_active_session_rejected(self):
        self.coordinator.start(self.request(), "piper-tts", self.snapshot)
        with self.assertRaises(VoiceSessionError):
            self.coordinator.start(self.request(), "piper-tts", self.snapshot)

    def test_missing_final_chunk_fails_closed(self):
        worker = FakeWorker([AudioChunk("session-1", 0, b"pcm")])
        coordinator = VoiceSessionCoordinator(self.gate, self.registry, lambda: worker,
                                               lambda: self.snapshot, clock_ms=lambda: self.now)
        session = coordinator.start(self.request(), "piper-tts", self.snapshot)
        with self.assertRaises(VoiceSessionError):
            list(session)
        self.assertEqual(session.state, VoiceSessionState.FAILED)
        self.assertTrue(worker.cancelled)

    def test_guardian_revocation_interrupts_blocked_audio_read(self):
        import threading
        class BlockingWorker(FakeWorker):
            def __init__(self):
                super().__init__()
                self.started = threading.Event()
                self.release = threading.Event()
            def synthesize(self, request, provider_id):
                def stream():
                    self.started.set()
                    self.release.wait(2)
                    if self.revoked:
                        raise RuntimeError("worker was revoked")
                    yield AudioChunk(request.request_id, 0, b"late", True)
                return stream()
            def revoke(self):
                self.revoked = True
                self.cancelled = True
                self.release.set()
                return True
        worker = BlockingWorker()
        coordinator = VoiceSessionCoordinator(self.gate, self.registry, lambda: worker,
                                               lambda: self.snapshot, clock_ms=lambda: self.now)
        session = coordinator.start(self.request(), "piper-tts", self.snapshot)
        errors = []
        def read_chunk():
            try:
                next(session)
            except StopIteration:
                pass
            except Exception as exc:
                errors.append(exc)
        reader = threading.Thread(target=read_chunk)
        reader.start()
        self.assertTrue(worker.started.wait(1))
        event = VerifiedGuardianEvent("guardian-daemon", 1, 2, 5000, "consent_revoked", "session-1")
        self.assertEqual(self.registry.handle_verified_event(event), ("session-1",))
        reader.join(1)
        self.assertFalse(reader.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(session.state, VoiceSessionState.REVOKED)
        self.assertEqual(self.coordinator.active_sessions, ())


if __name__ == "__main__":
    unittest.main()
