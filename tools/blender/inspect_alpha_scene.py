"""Read-only structural inspection of an ALPHA Blender scene."""
from __future__ import annotations
import json
import sys


def inspect_objects(objects):
    meshes, armatures, other = [], [], []
    for obj in objects:
        name = str(getattr(obj, "name", ""))
        kind = getattr(obj, "type", None)
        if kind == "MESH":
            data = getattr(obj, "data", None)
            shape_keys = getattr(data, "shape_keys", None)
            key_blocks = getattr(shape_keys, "key_blocks", None) if shape_keys else None
            meshes.append({
                "object": name,
                "data": str(getattr(data, "name", "")),
                "vertices": len(getattr(data, "vertices", ())),
                "polygons": len(getattr(data, "polygons", ())),
                "shape_keys": [str(key.name) for key in key_blocks] if key_blocks else [],
            })
        elif kind == "ARMATURE":
            data = getattr(obj, "data", None)
            armatures.append({
                "object": name,
                "data": str(getattr(data, "name", "")),
                "bones": [str(bone.name) for bone in getattr(data, "bones", ())],
            })
        else:
            other.append({"object": name, "type": str(kind or "UNKNOWN")})

    issues = []
    if not meshes:
        issues.append("No mesh object found")
    if not armatures:
        issues.append("No armature object found")
    if meshes and not any(item["shape_keys"] for item in meshes):
        issues.append("No mesh shape keys found; facial blendshape capability is unverified")
    if armatures and not any(item["bones"] for item in armatures):
        issues.append("Armature objects have no bones")
    return {
        "schema_version": "0.1",
        "inspection": "READ_ONLY",
        "status": "STRUCTURE_PRESENT" if not issues else "INCOMPLETE",
        "mesh_count": len(meshes),
        "armature_count": len(armatures),
        "meshes": meshes,
        "armatures": armatures,
        "other_objects": other,
        "issues": issues,
        "claims": {
            "geometry_quality_verified": False,
            "identity_likeness_verified": False,
            "deformation_quality_verified": False,
            "rig_profile_compatibility_verified": False,
            "animation_runtime_verified": False,
        },
    }


def main() -> int:
    try:
        import bpy
    except ImportError:
        print("ERROR: run this script with Blender's Python runtime", file=sys.stderr)
        return 2
    report = inspect_objects(bpy.context.scene.objects)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["status"] == "STRUCTURE_PRESENT" else 1


if __name__ == "__main__":
    raise SystemExit(main())
