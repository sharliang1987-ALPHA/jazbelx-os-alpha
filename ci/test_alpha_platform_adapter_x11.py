import importlib.util
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-platform-adapter-x11.py"
spec = importlib.util.spec_from_file_location("alpha_x11_adapter", SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class X11AdapterTests(unittest.TestCase):
    def test_display_uses_xft_dpi_for_logical_size(self):
        result = module.parse_display(
            "Screen 0: minimum 8 x 8, current 1920 x 1080\neDP-1 connected primary 1920x1080+0+0",
            "Xft.dpi: 120\n"
        )
        self.assertEqual(result["width_dp"], 1536)
        self.assertEqual(result["height_dp"], 864)
        self.assertEqual(result["orientation"], "landscape")
        self.assertEqual(result["scale_source"], "xft-dpi")

    def test_missing_dpi_uses_marked_default(self):
        result = module.parse_display("DP-1 connected 800x1280+0+0", "")
        self.assertEqual(result["scale_source"], "default-96dpi")
        self.assertEqual(result["orientation"], "portrait")

    def test_rejects_missing_active_display(self):
        with self.assertRaises(ValueError):
            module.parse_display("eDP-1 connected (normal left inverted)", "")

    def test_rejects_implausible_dpi(self):
        with self.assertRaises(ValueError):
            module.parse_display("DP-1 connected 1920x1080+0+0", "Xft.dpi: 10")

    def test_input_capabilities_are_normalized(self):
        devices = """⎜   ↳ USB Optical Mouse                  [slave  pointer (2)]
⎜   ↳ Integrated Touchscreen             [slave  pointer (11)]
⎜   ↳ AT Translated Set 2 keyboard        [slave  keyboard (3)]"""
        self.assertEqual(module.parse_inputs(devices), ["keyboard", "pointer", "touch"])

    def test_no_invented_input_capability(self):
        self.assertEqual(module.parse_inputs("Virtual core pointer"), [])


if __name__ == "__main__":
    unittest.main()
