#!/usr/bin/env python3
"""Static regression checks for the packaged Openbox desktop configuration."""
import xml.etree.ElementTree as ET
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/etc/xdg/openbox"
NS = {"ob": "http://openbox.org/3.4/rc", "menu": "http://openbox.org/3.4/menu"}

class OpenboxConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rc_path = ROOT / "rc.xml"
        cls.menu_path = ROOT / "menu.xml"
        cls.rc = ET.parse(cls.rc_path).getroot()
        cls.menu = ET.parse(cls.menu_path).getroot()

    def test_root_menu_is_defined_and_referenced(self):
        refs = [n.text for n in self.rc.findall(".//ob:menu/ob:file", NS)]
        self.assertIn("/etc/xdg/openbox/menu.xml", refs)
        ids = {n.attrib.get("id") for n in self.menu.findall(".//menu:menu", NS)}
        self.assertIn("root-menu", ids)

    def test_right_click_opens_root_menu(self):
        binds = self.rc.findall(".//ob:context[@name='Root']/ob:mousebind", NS)
        self.assertTrue(any(
            b.attrib.get("button") == "Right"
            and b.attrib.get("action") == "Press"
            and b.find("ob:action[@name='ShowMenu']/ob:menu", NS) is not None
            and b.find("ob:action[@name='ShowMenu']/ob:menu", NS).text == "root-menu"
            for b in binds
        ))

    def test_recovery_shortcuts_are_defined(self):
        keys = {n.attrib.get("key") for n in self.rc.findall(".//ob:keyboard/ob:keybind", NS)}
        self.assertTrue({"W-Return", "A-F2", "W-e", "W-r"}.issubset(keys))

    def test_menu_has_recovery_actions(self):
        labels = {n.attrib.get("label") for n in self.menu.findall(".//menu:item", NS)}
        self.assertTrue({"Terminal", "Archivos", "Ejecutar aplicación", "Recargar escritorio"}.issubset(labels))


    def test_pcmanfm_is_installed_and_supervised_as_desktop(self):
        packages = (ROOT.parents[3] / "package-lists/alpha-core.list.chroot").read_text(encoding="utf-8")
        supervisor = (ROOT.parents[2] / "usr/lib/alpha/guardian/session-component-supervisor.sh").read_text(encoding="utf-8")
        autostart = (ROOT / "autostart").read_text(encoding="utf-8")
        self.assertIn("pcmanfm", packages.split())
        self.assertIn('"$PCMANFM" --desktop --profile=alpha', supervisor)
        self.assertIn("probe_pcmanfm_desktop", supervisor)
        self.assertIn("PCMANFM_DESKTOP_VISIBLE", supervisor)
        self.assertIn('search --onlyvisible --class pcmanfm', supervisor)
        self.assertIn('search --onlyvisible --class tint2', supervisor)
        self.assertIn("session-component-supervisor.sh", autostart)

    def test_session_supervisor_stops_all_workers_on_termination(self):
        supervisor = (ROOT.parents[2] / "usr/lib/alpha/guardian/session-component-supervisor.sh").read_text(encoding="utf-8")
        self.assertIn("trap stop_children TERM INT HUP", supervisor)
        self.assertIn('kill "$child"', supervisor)
        self.assertIn("SESSION_SUPERVISOR_STOPPED", supervisor)
        self.assertIn('"$TINT2" &', supervisor)
        self.assertIn('wait "$tint2_pid"', supervisor)

    def test_desktop_smoke_uses_targeted_window_lookup(self):
        smoke = (ROOT.parents[2] / "usr/lib/alpha/guardian/desktop-smoke-test.sh").read_text(encoding="utf-8")
        self.assertIn('search --onlyvisible --class "$wanted"', smoke)
        self.assertNotIn('xwininfo" -root -tree', smoke)

if __name__ == "__main__":
    unittest.main(verbosity=2)
