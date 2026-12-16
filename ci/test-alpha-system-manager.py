#!/usr/bin/env python3
import importlib.util, json, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
MODULE=Path(__file__).parents[1]/"alpha-layer/config/includes.chroot/usr/lib/alpha/system_manager.py"
spec=importlib.util.spec_from_file_location("alpha_system_manager",MODULE)
module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)

class SystemManagerTests(unittest.TestCase):
    def test_report_is_atomic_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/"nested"/"status.json"; payload={"status":"ok","upgrade_count":1,"packages":["demo"]}
            module.write_report(payload,target); self.assertEqual(json.loads(target.read_text()),payload)
    def test_cli_rejects_unknown_arguments(self): self.assertEqual(module.main(["--install"]),2)
    def test_apply_requires_root(self):
        with self.assertRaises(PermissionError): module.apply_updates("a"*64,geteuid=lambda:1000)
    def test_apply_rejects_stale_plan_without_installing(self):
        calls=[]
        def runner(command,**kwargs):
            calls.append(command); return SimpleNamespace(returncode=0,stdout="Inst demo [1] (2 repo [amd64])\n",stderr="")
        with self.assertRaisesRegex(RuntimeError,"plan cambió"): module.apply_updates("0"*64,runner=runner,geteuid=lambda:0)
        self.assertEqual(len(calls),1); self.assertIn("-s",calls[0])
    def test_apply_runs_one_upgrade_after_matching_plan(self):
        commands=[]
        def runner(command,**kwargs):
            commands.append(command)
            if "-s" in command: return SimpleNamespace(returncode=0,stdout="Inst demo [1] (2 repo [amd64])\n",stderr="")
            return SimpleNamespace(returncode=0,stdout="upgrade complete",stderr="")
        fingerprint=module.package_fingerprint(["demo"])
        with tempfile.TemporaryDirectory() as tmp:
            old=module.REPORT; module.REPORT=Path(tmp)/"status.json"
            try: result=module.apply_updates(fingerprint,runner=runner,geteuid=lambda:0,report_destination=Path(tmp)/"status.json"); self.assertEqual(result["execution"],"completed")
            finally: module.REPORT=old
        self.assertEqual(sum(1 for c in commands if c[:2]==["apt-get","-s"]),2)
        self.assertEqual(sum(1 for c in commands if c[:2]==["apt-get","-y"]),1)
    def test_apply_rejects_invalid_fingerprint(self):
        with self.assertRaises(ValueError): module.apply_updates("../bad",geteuid=lambda:0)

if __name__=="__main__": unittest.main()
