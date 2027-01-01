import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from alpha_voice_asr_worker import (
    AlphaASRWorkerError, load_profile, validate_worker_identity,
)


class AlphaASRWorkerTests(unittest.TestCase):
    def test_profile_accepts_es_mx_streaming_cpu_candidate(self):
        path = Path(__file__).parents[3] / "alpha-layer/config/includes.chroot/etc/alpha/alpha-asr-profile.json"
        profile = load_profile(path)
        self.assertEqual(profile["locale"], "es-MX")
        self.assertFalse(profile["limits"]["transcript_persistence"])

    def test_profile_rejects_transcript_persistence(self):
        original = Path(__file__).parents[3] / "alpha-layer/config/includes.chroot/etc/alpha/alpha-asr-profile.json"
        profile = json.loads(original.read_text(encoding="utf-8"))
        profile["limits"]["transcript_persistence"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            path.write_text(json.dumps(profile), encoding="utf-8")
            with self.assertRaisesRegex(AlphaASRWorkerError, "persistence"):
                load_profile(path)

    def test_identity_rejects_wrong_effective_uid(self):
        actual_uid = os.geteuid()
        with patch("alpha_voice_asr_worker.os.geteuid", return_value=actual_uid + 1):
            with self.assertRaisesRegex(AlphaASRWorkerError, "UID"):
                validate_worker_identity(expected_uid=actual_uid, transport_gid=os.getgid())

    def test_identity_rejects_missing_transport_group(self):
        with patch("alpha_voice_asr_worker.os.geteuid", return_value=os.geteuid()), \
             patch("alpha_voice_asr_worker.os.getgroups", return_value=[]), \
             patch("alpha_voice_asr_worker.grp.getgrnam", side_effect=lambda name: type("G", (), {"gr_gid": 8000 if name == "audio" else 8001})()):
            with self.assertRaisesRegex(AlphaASRWorkerError, "transport"):
                validate_worker_identity(expected_uid=os.geteuid(), transport_gid=8002)


if __name__ == "__main__":
    unittest.main()
