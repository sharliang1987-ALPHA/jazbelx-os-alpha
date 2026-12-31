import json
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pipewire_capability_probe import (
    PipeWireCapabilityProbe,
    PipeWireProbeError,
)


def node(media_class):
    return {
        "id": 7,
        "type": "PipeWire:Interface:Node",
        "info": {"props": {"media.class": media_class}},
    }


class PipeWireCapabilityProbeTests(unittest.TestCase):
    def probe(self, objects, returncode=0):
        raw = json.dumps(objects).encode("utf-8")
        return PipeWireCapabilityProbe(
            run=lambda *args, **kwargs: SimpleNamespace(
                returncode=returncode, stdout=raw
            )
        )

    @patch("pipewire_capability_probe.shutil.which", return_value="/usr/bin/pw-dump")
    def test_detects_source_and_sink_nodes(self, _which):
        state = self.probe([node("Audio/Source"), node("Audio/Sink")]).inspect()
        self.assertTrue(state.microphone.available)
        self.assertEqual(state.microphone.node_count, 1)
        self.assertTrue(state.speaker.available)
        self.assertEqual(state.speaker.node_count, 1)
        self.assertTrue(state.audio_backend_ready)

    @patch("pipewire_capability_probe.shutil.which", return_value="/usr/bin/pw-dump")
    def test_missing_nodes_are_reported_unavailable(self, _which):
        state = self.probe([]).inspect()
        self.assertFalse(state.microphone.available)
        self.assertFalse(state.speaker.available)
        self.assertFalse(state.audio_backend_ready)

    @patch("pipewire_capability_probe.shutil.which", return_value="/usr/bin/pw-dump")
    def test_virtual_and_non_audio_nodes_do_not_count(self, _which):
        state = self.probe([
            node("Audio/Source/Virtual"),
            node("Audio/Sink/Virtual"),
            {"type": "PipeWire:Interface:Device", "info": {"props": {
                "media.class": "Audio/Sink"
            }}},
        ]).inspect()
        self.assertFalse(state.microphone.available)
        self.assertFalse(state.speaker.available)

    @patch("pipewire_capability_probe.shutil.which", return_value=None)
    def test_missing_pw_dump_fails_closed(self, _which):
        with self.assertRaisesRegex(PipeWireProbeError, "not installed"):
            self.probe([]).inspect()

    @patch("pipewire_capability_probe.shutil.which", return_value="/usr/bin/pw-dump")
    def test_nonzero_process_status_fails_closed(self, _which):
        with self.assertRaisesRegex(PipeWireProbeError, "unsuccessful"):
            self.probe([], returncode=1).inspect()

    @patch("pipewire_capability_probe.shutil.which", return_value="/usr/bin/pw-dump")
    def test_invalid_json_fails_closed(self, _which):
        probe = PipeWireCapabilityProbe(
            run=lambda *a, **k: SimpleNamespace(returncode=0, stdout=b"{")
        )
        with self.assertRaisesRegex(PipeWireProbeError, "invalid JSON"):
            probe.inspect()

    @patch("pipewire_capability_probe.shutil.which", return_value="/usr/bin/pw-dump")
    def test_oversized_output_fails_closed(self, _which):
        probe = PipeWireCapabilityProbe(
            run=lambda *a, **k: SimpleNamespace(returncode=0, stdout=b" " * 2048),
            max_output_bytes=1024,
        )
        with self.assertRaisesRegex(PipeWireProbeError, "exceeds"):
            probe.inspect()

    @patch("pipewire_capability_probe.shutil.which", return_value="/usr/bin/pw-dump")
    def test_malformed_node_object_fails_closed(self, _which):
        with self.assertRaisesRegex(PipeWireProbeError, "malformed"):
            self.probe([None]).inspect()

    @patch("pipewire_capability_probe.shutil.which", return_value="/usr/bin/pw-dump")
    def test_timeout_fails_closed(self, _which):
        def timeout(*args, **kwargs):
            raise subprocess.TimeoutExpired("pw-dump", kwargs["timeout"])
        probe = PipeWireCapabilityProbe(run=timeout)
        with self.assertRaisesRegex(PipeWireProbeError, "timed out"):
            probe.inspect()

    def test_rejects_invalid_configuration(self):
        with self.assertRaises(ValueError):
            PipeWireCapabilityProbe(executable="pw-dump")
        with self.assertRaises(ValueError):
            PipeWireCapabilityProbe(timeout_seconds=0)


if __name__ == "__main__":
    unittest.main()
