import ast
import unittest
from pathlib import Path

APP = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/local/bin/alpha-installer-preflight.py"
DESKTOP = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/share/applications/alpha-installer-preflight.desktop"


class InstallerPreflightPanelTests(unittest.TestCase):
    def test_panel_is_valid_python_syntax(self):
        ast.parse(APP.read_text(encoding="utf-8"), filename=str(APP))

    def test_launcher_points_to_preflight_panel(self):
        desktop = DESKTOP.read_text(encoding="utf-8")
        self.assertIn("Exec=/usr/bin/python3 /usr/local/bin/alpha-installer-preflight.py", desktop)
        self.assertIn("Terminal=false", desktop)

    def test_panel_runs_inventory_and_planner_without_shell(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("alpha-hardware-inventory.py", source)
        self.assertIn("alpha-compatibility-planner.py", source)
        self.assertIn("subprocess.run(", source)
        self.assertNotIn("shell=True", source)

    def test_panel_exports_only_after_explicit_user_action(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("asksaveasfilename", source)
        self.assertIn("alpha-profile-contract.py", source)
        self.assertIn("validation.get", source)
        self.assertIn("approval_status", source)
        self.assertIn("not-approved-for-application", source)
        self.assertIn("self.last_report", source)
        self.assertIn("Exportar plan de adaptación", source)

    def test_panel_runs_read_only_target_inventory(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("alpha-target-inventory.py", source)
        self.assertIn("self._render_disks(target_inventory)", source)
        self.assertIn("NO SELECCIONABLE AÚN", source)


    def test_panel_offers_only_optional_read_only_existing_os_inspection(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("alpha-os-inspector.py", source)
        self.assertIn("inspect_existing_os", source)
        self.assertIn('mount.get("read_only") is True', source)
        self.assertIn('role != "live-installation-media"', source)
        self.assertIn("--confirm-read-only-inspection", source)
        self.assertIn("askyesno", source)
        self.assertIn("No hay particiones de destino ya montadas", source)


    def test_panel_distinguishes_identified_and_incomplete_windows_evidence(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn('status == "identified-windows"', source)
        self.assertIn('status == "possible-windows-incomplete-evidence"', source)
        self.assertIn("no se leyó el registro", source)

    def test_panel_excludes_active_root_boot_and_efi_mounts(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn('mountpoint not in {"/", "/boot", "/boot/efi", "/efi"}', source)
        self.assertIn('role == "manually-mounted-volume"', source)

    def test_panel_keeps_inspection_results_in_memory_and_maps_them_to_disks(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("self.inspection_results[mountpoint] = result", source)
        self.assertIn("self._render_disks(inventory)", source)


    def test_panel_runs_orchestrator_protection_review_before_target_selection(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("alpha-installation-orchestrator.py", source)
        self.assertIn("review_installation_protection", source)
        self.assertIn("Revisar protección de instalación", source)
        self.assertIn("alpha-protection-", source)
        self.assertIn("existing_os_protection", source)
        self.assertIn("ningún disco seleccionado", source)

    def test_disk_renderer_initializes_partitions_before_inspection_loop(self):
        source = APP.read_text(encoding="utf-8")
        start = source.index("    def _render_disks")
        end = source.index("    def inspect_existing_os", start)
        renderer = source[start:end]
        self.assertLess(renderer.index('partitions = disk.get("partitions") or []'),
                        renderer.index("for partition in partitions:"))

    def test_panel_integrates_explicit_read_only_partition_table_reader(self):
        source = APP.read_text(encoding="utf-8")
        self.assertIn("alpha-partition-table-reader.py", source)
        self.assertIn("read_partition_table", source)
        self.assertIn("sfdisk --json", source)
        self.assertIn("identity_entry.get().strip() != identity", source)
        self.assertIn("identity_entry.get().strip() != identity", source)
        self.assertIn("--confirm-device", source)
        self.assertIn("--identity-fingerprint", source)
        self.assertIn("--inventory-json", source)
        self.assertIn("solo lectura", source.lower())

    def test_panel_has_no_disk_mutation_or_partition_commands(self):
        source = APP.read_text(encoding="utf-8").lower()
        for forbidden in ("parted ", "fdisk ", "mkfs.", "wipefs ", "dd if="):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
