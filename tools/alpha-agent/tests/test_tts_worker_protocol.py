import json, struct, unittest
from tts_contract import AudioChunk
from tts_worker_protocol import (WorkerRequest, TTSProtocolError, read_frame, write_frame, encode_request,
    decode_request, encode_audio_chunk, decode_audio_chunk, encode_cancel, decode_cancel)


class TTSWorkerProtocolTests(unittest.TestCase):
    def test_request_round_trip(self):
        item = WorkerRequest("r-1", "Hola, Shar.", "piper-tts")
        self.assertEqual(decode_request(encode_request(item)), item)

    def test_rejects_oversized_text(self):
        with self.assertRaises(TTSProtocolError):
            WorkerRequest("r", "x" * 4001, "piper-tts")

    def test_audio_round_trip(self):
        item = AudioChunk("r", 2, b"\x00\x01\x02", True)
        self.assertEqual(decode_audio_chunk(encode_audio_chunk(item)), item)

    def test_audio_oversize_rejected(self):
        payload = b"x" * (256 * 1024 + 1)
        header = json.dumps({"kind":"audio","request_id":"r","sequence":0,
            "final":True,"payload_length":len(payload)}, separators=(",", ":")).encode()
        frame = struct.pack("!I", len(header)) + header + payload
        with self.assertRaises(TTSProtocolError):
            decode_audio_chunk(frame)

    def test_audio_length_mismatch_rejected(self):
        with self.assertRaises(TTSProtocolError):
            decode_audio_chunk(encode_audio_chunk(AudioChunk("r", 0, b"123", True))[:-1])

    def test_cancel_round_trip(self):
        self.assertEqual(decode_cancel(encode_cancel("r-2")), "r-2")

    def test_duplicate_json_keys_rejected(self):
        raw = b'\x00\x00\x00\x29{"kind":"cancel","kind":"cancel","request_id":"r"}'
        with self.assertRaises(TTSProtocolError):
            decode_cancel(raw)

    def test_trailing_control_payload_rejected(self):
        with self.assertRaises(TTSProtocolError):
            decode_request(encode_request(WorkerRequest("r", "Hola", "piper")) + b"x")

    def test_unknown_audio_fields_rejected(self):
        header = json.dumps({"kind":"audio","request_id":"r","sequence":0,
            "final":True,"payload_length":1,"extra":1}, separators=(",", ":")).encode()
        with self.assertRaises(TTSProtocolError):
            decode_audio_chunk(struct.pack("!I", len(header)) + header + b"x")


if __name__ == "__main__":
    unittest.main()
