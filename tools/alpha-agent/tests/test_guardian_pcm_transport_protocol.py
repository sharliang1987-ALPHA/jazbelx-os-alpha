import json
import struct
import unittest

from guardian_pcm_transport_protocol import (
    GuardianPCMFrame, GuardianPCMFrameValidator, GuardianPCMProtocolError,
    encode_pcm_frame, decode_pcm_frame, MAX_PCM_PAYLOAD_BYTES,
)


class GuardianPCMTransportProtocolTests(unittest.TestCase):
    def frame(self, **changes):
        values = dict(
            session_id="session-42", generation=7, sequence=0,
            captured_monotonic_ms=1000, sample_rate_hz=16000,
            channels=1, payload=b"\\x00\\x01" * 160,
        )
        values.update(changes)
        return GuardianPCMFrame(**values)

    def test_round_trip_preserves_pcm_and_session_metadata(self):
        item = self.frame()
        self.assertEqual(decode_pcm_frame(encode_pcm_frame(item)), item)

    def test_rejects_payload_over_limit(self):
        with self.assertRaises(GuardianPCMProtocolError):
            self.frame(payload=b"x" * (MAX_PCM_PAYLOAD_BYTES + 1))

    def test_rejects_unaligned_pcm(self):
        with self.assertRaises(GuardianPCMProtocolError):
            self.frame(payload=b"abc")

    def test_rejects_duplicate_json_fields(self):
        header = (b'{"protocol":"alpha.guardian.pcm.v1","protocol":"alpha.guardian.pcm.v1",'
                  b'"session_id":"s","generation":1,"sequence":0,"captured_monotonic_ms":1000,'
                  b'"sample_rate_hz":16000,"channels":1,"encoding":"pcm_s16le","payload_length":2}')
        with self.assertRaises(GuardianPCMProtocolError):
            decode_pcm_frame(struct.pack("!I", len(header)) + header + b"\\x00\\x00")

    def test_rejects_trailing_bytes_and_length_mismatch(self):
        encoded = encode_pcm_frame(self.frame())
        with self.assertRaises(GuardianPCMProtocolError):
            decode_pcm_frame(encoded + b"x")

    def test_validator_accepts_increasing_frames_for_bound_session(self):
        validator = GuardianPCMFrameValidator(
            session_id="session-42", generation=7, clock_ms=lambda: 1000
        )
        self.assertEqual(validator.validate(self.frame(sequence=1)).sequence, 1)
        self.assertEqual(validator.validate(self.frame(sequence=2)).sequence, 2)

    def test_validator_rejects_replay(self):
        validator = GuardianPCMFrameValidator(
            session_id="session-42", generation=7, clock_ms=lambda: 1000
        )
        validator.validate(self.frame(sequence=3))
        with self.assertRaisesRegex(GuardianPCMProtocolError, "replay"):
            validator.validate(self.frame(sequence=3))

    def test_validator_rejects_other_session_and_generation(self):
        validator = GuardianPCMFrameValidator(
            session_id="session-42", generation=7, clock_ms=lambda: 1000
        )
        with self.assertRaisesRegex(GuardianPCMProtocolError, "another session"):
            validator.validate(self.frame(session_id="other"))
        with self.assertRaisesRegex(GuardianPCMProtocolError, "generation"):
            validator.validate(self.frame(generation=8))

    def test_validator_rejects_stale_or_future_frame(self):
        validator = GuardianPCMFrameValidator(
            session_id="session-42", generation=7, clock_ms=lambda: 2000,
            max_age_ms=500, max_future_skew_ms=25,
        )
        with self.assertRaisesRegex(GuardianPCMProtocolError, "stale"):
            validator.validate(self.frame(captured_monotonic_ms=1000))
        with self.assertRaisesRegex(GuardianPCMProtocolError, "future"):
            validator.validate(self.frame(captured_monotonic_ms=2100))


if __name__ == "__main__":
    unittest.main()
