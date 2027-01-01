import sys
import types
from build_alpha_body_scaffold_scene import build_scene

def test_build_scene_calls_existing_builders(monkeypatch):
    calls=[]
    torso=types.ModuleType("build_alpha_torso_quad_scaffold")
    limbs=types.ModuleType("build_alpha_limb_quad_scaffolds")
    torso.build_torso_scaffold=lambda: calls.append("torso") or {"status":"torso"}
    limbs.build_limb_scaffolds=lambda: calls.append("limbs") or {"status":"limbs"}
    monkeypatch.setitem(sys.modules,"build_alpha_torso_quad_scaffold",torso)
    monkeypatch.setitem(sys.modules,"build_alpha_limb_quad_scaffolds",limbs)
    result=build_scene()
    assert calls==["torso","limbs"]
    assert result["status"]=="PROVISIONAL_BODY_SCAFFOLD_SCENE_BUILT"
    assert result["mesh_connections_created"] is False
    assert result["anatomy_verified"] is False

def test_build_scene_never_claims_rig_ready(monkeypatch):
    torso=types.ModuleType("build_alpha_torso_quad_scaffold")
    limbs=types.ModuleType("build_alpha_limb_quad_scaffolds")
    torso.build_torso_scaffold=lambda: {}
    limbs.build_limb_scaffolds=lambda: {}
    monkeypatch.setitem(sys.modules,"build_alpha_torso_quad_scaffold",torso)
    monkeypatch.setitem(sys.modules,"build_alpha_limb_quad_scaffolds",limbs)
    assert build_scene()["rig_ready"] is False
