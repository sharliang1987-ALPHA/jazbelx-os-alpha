"""Read-only scene inventory preflight for ALPHA shoulder/hip transitions.

Checks expected Blender objects and their declared stages. It does not measure
surface fit, alter geometry, weld boundaries, or approve anatomy/topology.
"""
from __future__ import annotations
import json

BODY_COLLECTION = "ALPHA_BODY_RETOPO_MESH"
GUIDE_COLLECTION = "ALPHA_BODY_RETOPO_GUIDES"
TORSO_OBJECT = "ALPHA_TorsoPelvis_QuadScaffold_v0_1"
REQUIRED = {
    "shoulder_L": ("ALPHA_RETOPO_GUIDE_shoulder_L", "ALPHA_ArmUpper_L_QuadScaffold_v0_1"),
    "shoulder_R": ("ALPHA_RETOPO_GUIDE_shoulder_R", "ALPHA_ArmUpper_R_QuadScaffold_v0_1"),
    "hip_L": ("ALPHA_RETOPO_GUIDE_hip_L", "ALPHA_Thigh_L_QuadScaffold_v0_1"),
    "hip_R": ("ALPHA_RETOPO_GUIDE_hip_R", "ALPHA_Thigh_R_QuadScaffold_v0_1"),
}

def evaluate_inventory(object_records):
    """Evaluate {object_name: {'type': str, 'properties': dict}} inventory."""
    if not isinstance(object_records, dict):
        raise ValueError("object_records must be a dictionary")
    expected = {TORSO_OBJECT}
    for guide_name, limb_name in REQUIRED.values():
        expected.update((guide_name, limb_name))
    missing = sorted(name for name in expected if name not in object_records)
    results = {}
    for region, (guide_name, limb_name) in REQUIRED.items():
        guide = object_records.get(guide_name)
        limb = object_records.get(limb_name)
        results[region] = {
            "guide_present": guide is not None and guide.get("type") == "CURVE",
            "limb_present": limb is not None and limb.get("type") == "MESH",
            "guide_name": guide_name,
            "limb_name": limb_name,
        }
    torso = object_records.get(TORSO_OBJECT)
    torso_present = torso is not None and torso.get("type") == "MESH"
    inventory_complete = not missing and torso_present and all(
        item["guide_present"] and item["limb_present"] for item in results.values()
    )
    return {
        "status": "SCENE_INVENTORY_COMPLETE" if inventory_complete else "SCENE_INVENTORY_INCOMPLETE",
        "torso_scaffold_present": torso_present,
        "regions": results,
        "missing_expected_objects": missing,
        "scene_inventory_complete": inventory_complete,
        "surface_fit_evaluated": False,
        "boundary_correspondence_evaluated": False,
        "transition_patch_created": False,
        "mesh_welded": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False,
        "note": "Presence and object type do not establish anatomical alignment or a valid shoulder/hip transition."
    }

def inspect_blender_scene():
    import bpy
    records = {}
    for name in (TORSO_OBJECT, *(x for pair in REQUIRED.values() for x in pair)):
        obj = bpy.data.objects.get(name)
        if obj is not None:
            records[name] = {
                "type": obj.type,
                "properties": {key: obj.get(key) for key in obj.keys()},
            }
    report = evaluate_inventory(records)
    report["body_collection_present"] = bpy.data.collections.get(BODY_COLLECTION) is not None
    report["guide_collection_present"] = bpy.data.collections.get(GUIDE_COLLECTION) is not None
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    inspect_blender_scene()
