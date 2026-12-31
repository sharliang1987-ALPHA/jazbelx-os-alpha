import unittest

from tts_contract import AudioChunk, AudioFormat, SynthesisMetadata, SynthesisRequest
from tts_runtime import ManagedTTSProvider, TTSRuntimeError


class FakeProvider:
    provider_id = "fake-tts"

    def __init__(self, chunks=None):
        self.chunks = chunks if chunks is not None else [AudioChunk("req", 0, b"abcd", True)]
        self.closed = False
        self.calls = 0

    def synthesize(self, request):
        self.calls += 1
        normalized = [
            AudioChunk(request.request_id, item.sequence, item.payload, item.final)
            for item in self.chunks
        ]
        metadata = SynthesisMetadata(request.request_id, AudioFormat(24000, 1, "pcm_s16le", "raw"),
            None, "pcm_s16le", self.provider_id)
        return metadata, iter(normalized)

    def close(self):
        self.closed = True


class Clock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value


class TTSRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.request = SynthesisRequest("req", "Hola, Shar.")
        self.provider = FakeProvider()
        self.factory_calls = 0

        def factory():
            self.factory_calls += 1
            return self.provider

        self.factory = factory

    def test_factory_is_lazy_and_loads_once(self):
        runtime = ManagedTTSProvider(self.factory)
        self.assertEqual(runtime.state, runtime.UNLOADED)
        _, chunks = runtime.synthesize(self.request)
        self.assertEqual(self.factory_calls, 1)
        self.assertEqual(runtime.state, runtime.SYNTHESIZING)
        self.assertEqual(len(list(chunks)), 1)
        self.assertEqual(runtime.state, runtime.READY)
        _, unused = runtime.synthesize(self.request)
        unused.close()
        self.assertEqual(runtime.state, runtime.READY)
        self.assertEqual(self.factory_calls, 1)
        runtime.close()

    def test_rejects_concurrent_synthesis(self):
        runtime = ManagedTTSProvider(self.factory)
        _, stream = runtime.synthesize(self.request)
        with self.assertRaises(TTSRuntimeError):
            runtime.synthesize(self.request)
        stream.close()
        runtime.close()

    def test_enforces_text_budget(self):
        runtime = ManagedTTSProvider(self.factory, max_request_chars=4)
        with self.assertRaises(TTSRuntimeError):
            runtime.synthesize(self.request)
        self.assertEqual(self.factory_calls, 0)

    def test_enforces_audio_byte_budget(self):
        runtime = ManagedTTSProvider(self.factory, max_audio_bytes=3)
        _, stream = runtime.synthesize(self.request)
        with self.assertRaises(TTSRuntimeError):
            list(stream)
        self.assertEqual(runtime.state, runtime.READY)
        runtime.close()

    def test_deadline_checked_between_chunks(self):
        clock = Clock()
        self.provider.chunks = [
            AudioChunk("req", 0, b"aa"),
            AudioChunk("req", 1, b"bb", True),
        ]
        runtime = ManagedTTSProvider(self.factory, timeout_seconds=1, monotonic=clock)
        _, stream = runtime.synthesize(self.request)
        self.assertEqual(next(stream).sequence, 0)
        clock.value = 2
        with self.assertRaises(TTSRuntimeError):
            next(stream)
        self.assertEqual(runtime.state, runtime.READY)
        runtime.close()

    def test_cancellation_is_cooperative(self):
        self.provider.chunks = [
            AudioChunk("req", 0, b"aa"),
            AudioChunk("req", 1, b"bb", True),
        ]
        runtime = ManagedTTSProvider(self.factory)
        _, stream = runtime.synthesize(self.request)
        self.assertTrue(runtime.cancel_current())
        with self.assertRaises(TTSRuntimeError):
            next(stream)
        self.assertFalse(runtime.cancel_current())
        runtime.close()

    def test_close_defers_provider_disposal_until_stream_stops(self):
        runtime = ManagedTTSProvider(self.factory)
        _, stream = runtime.synthesize(self.request)
        runtime.close()
        self.assertEqual(runtime.state, runtime.CLOSED)
        self.assertFalse(self.provider.closed)
        with self.assertRaises(TTSRuntimeError):
            next(stream)
        self.assertTrue(self.provider.closed)
        self.assertEqual(runtime.state, runtime.CLOSED)

    def test_close_before_first_iteration_releases_runtime(self):
        runtime = ManagedTTSProvider(self.factory)
        _, stream = runtime.synthesize(self.request)
        stream.close()
        self.assertEqual(runtime.state, runtime.READY)
        runtime.close()
        self.assertTrue(self.provider.closed)

    def test_close_unloaded_runtime(self):
        runtime = ManagedTTSProvider(self.factory)
        runtime.close()
        self.assertEqual(runtime.state, runtime.CLOSED)
        self.assertEqual(self.factory_calls, 0)

    def test_provider_factory_failure_is_terminal(self):
        runtime = ManagedTTSProvider(lambda: (_ for _ in ()).throw(RuntimeError("load failed")))
        with self.assertRaises(RuntimeError):
            runtime.synthesize(self.request)
        self.assertEqual(runtime.state, runtime.FAILED)
        with self.assertRaises(TTSRuntimeError):
            runtime.synthesize(self.request)

    def test_invalid_configuration_rejected(self):
        for kwargs in (
            {"max_request_chars": 0},
            {"max_audio_bytes": 0},
            {"timeout_seconds": float("inf")},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    ManagedTTSProvider(self.factory, **kwargs)


if __name__ == "__main__":
    unittest.main()
