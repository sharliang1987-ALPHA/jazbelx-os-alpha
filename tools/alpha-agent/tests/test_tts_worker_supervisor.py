import socket, tempfile, textwrap, unittest, threading, time
from pathlib import Path
from tts_contract import SynthesisRequest
from tts_worker_supervisor import TTSWorkerConfig, TTSWorkerLimits, TTSWorkerSupervisor, TTSWorkerError


class TTSWorkerSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.model = root / "voice.onnx"
        self.model.write_bytes(b"test-model")
        self.script = root / "fake_worker.py"
        module_dir = str(Path(__file__).resolve().parent.parent)
        source = """
import argparse, socket, sys
sys.path.insert(0, MODULE_DIR)
from tts_worker_protocol import read_frame, write_frame, decode_request, encode_audio_chunk
from tts_contract import AudioChunk
p=argparse.ArgumentParser()
p.add_argument('--socket-fd',type=int,required=True)
p.add_argument('--provider-id',required=True)
p.add_argument('--model-path',required=True)
a=p.parse_args()
s=socket.socket(fileno=a.socket_fd)
r=decode_request(read_frame(s))
write_frame(s, encode_audio_chunk(AudioChunk(r.request_id,0,b'pcm',True)))
s.close()
""".replace("MODULE_DIR", repr(module_dir))
        self.script.write_text(textwrap.dedent(source), encoding="utf-8")
        config = TTSWorkerConfig("piper-tts", str(self.model), str(self.script))
        self.supervisor = TTSWorkerSupervisor({"piper-tts": config},
            limits=TTSWorkerLimits(timeout_seconds=5, cpu_seconds=4, memory_bytes=1024*1024*1024))

    def tearDown(self):
        self.temp.cleanup()

    def test_worker_process_streams_audio_and_exits(self):
        chunks = list(self.supervisor.synthesize(SynthesisRequest("req-1", "Hola, Shar."), "piper-tts"))
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].payload, b"pcm")
        self.assertTrue(chunks[0].final)
        self.assertFalse(self.supervisor.active)

    def test_provider_not_allowlisted_is_rejected(self):
        with self.assertRaises(TTSWorkerError):
            list(self.supervisor.synthesize(SynthesisRequest("r", "Hola"), "unknown"))

    def test_worker_configuration_requires_existing_model(self):
        config = TTSWorkerConfig("piper-tts", "/missing/model.onnx", str(self.script))
        with self.assertRaises(TTSWorkerError):
            TTSWorkerSupervisor({"piper-tts": config})

    def test_revoke_latches_worker_even_before_first_synthesis(self):
        self.assertFalse(self.supervisor.revoke())
        self.assertTrue(self.supervisor.revoked)
        with self.assertRaises(TTSWorkerError):
            list(self.supervisor.synthesize(SynthesisRequest("r", "Hola"), "piper-tts"))

    def test_request_text_limit_is_enforced(self):
        with self.assertRaises(TTSWorkerError):
            list(self.supervisor.synthesize(SynthesisRequest("r", "x"*4001), "piper-tts"))


if __name__ == "__main__":
    unittest.main()
