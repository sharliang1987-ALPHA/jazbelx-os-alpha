"""Build the existing provisional ALPHA torso and limb scaffolds in one Blender scene."""
from __future__ import annotations
import json

def build_scene():
    from build_alpha_torso_quad_scaffold import build_torso_scaffold
    from build_alpha_limb_quad_scaffolds import build_limb_scaffolds
    torso=build_torso_scaffold()
    limbs=build_limb_scaffolds()
    report={
        "status":"PROVISIONAL_BODY_SCAFFOLD_SCENE_BUILT",
        "torso":torso,
        "limbs":limbs,
        "source_photos_modified":False,
        "anatomy_verified":False,
        "mesh_connections_created":False,
        "rig_ready":False,
        "next_step":"Run preflight_alpha_body_scaffold_scene.py and review its report before any transition geometry."
    }
    print(json.dumps(report,indent=2))
    return report

if __name__=="__main__":
    build_scene()
