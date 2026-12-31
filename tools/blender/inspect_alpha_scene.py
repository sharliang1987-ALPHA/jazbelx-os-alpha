"""Read-only structural inspection and rig-profile comparison for ALPHA scenes."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path


def inspect_objects(objects):
    meshes, armatures, other = [], [], []
    for obj in objects:
        name = str(getattr(obj, "name", ""))
        kind = getattr(obj, "type", None)
        if kind == "MESH":
            data = getattr(obj, "data", None)
            shape_keys = getattr(data, "shape_keys", None)
            key_blocks = getattr(shape_keys, "key_blocks", None) if shape_keys else None
            meshes.append({"object": name, "data": str(getattr(data, "name", "")),
                "vertices": len(getattr(data, "vertices", ())),
                "polygons": len(getattr(data, "polygons", ())),
                "shape_keys": [str(key.name) for key in key_blocks] if key_blocks else []})
        elif kind == "ARMATURE":
            data = getattr(obj, "data", None)
            armatures.append({"object": name, "data": str(getattr(data, "name", "")),
                "bones": [str(bone.name) for bone in getattr(data, "bones", ())]})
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
    return {"schema_version": "0.1", "inspection": "READ_ONLY",
        "status": "STRUCTURE_PRESENT" if not issues else "INCOMPLETE",
        "mesh_count": len(meshes), "armature_count": len(armatures),
        "meshes": meshes, "armatures": armatures, "other_objects": other,
        "issues": issues,
        "claims": {"geometry_quality_verified": False, "identity_likeness_verified": False,
            "deformation_quality_verified": False, "rig_profile_compatibility_verified": False,
            "animation_runtime_verified": False}}


def compare_profile_controls(report, profile):
    """Compare exact declared names; never infer aliases or axis conversions."""
    if not isinstance(profile, dict) or not isinstance(profile.get("controls"), list):
        raise ValueError("Rig profile must be an object with a controls array")
    controls = profile["controls"]
    if any(not isinstance(item, dict) or not isinstance(item.get("name"), str)
           or item.get("kind") not in {"blendshape", "bone", "parameter"} for item in controls):
        raise ValueError("Rig profile contains an invalid control declaration")
    shape_keys = {name for mesh in report["meshes"] for name in mesh["shape_keys"]}
    bones = {name for rig in report["armatures"] for name in rig["bones"]}
    missing_blendshapes, missing_bones, unverified_parameters = [], [], []
    for control in controls:
        name, kind = control["name"], control["kind"]
        if kind == "blendshape" and name not in shape_keys:
            missing_blendshapes.append(name)
        elif kind == "bone" and name not in bones:
            missing_bones.append(name)
        elif kind == "parameter":
            unverified_parameters.append(name)
    compatible = not (missing_blendshapes or missing_bones or unverified_parameters)
    return {"status": "COMPATIBLE" if compatible else (
            "INCOMPATIBLE" if missing_blendshapes or missing_bones else "INCOMPLETE"),
        "rig_id": profile.get("rig_id"), "checked_control_count": len(controls),
        "missing_blendshapes": sorted(missing_blendshapes),
        "missing_bones": sorted(missing_bones),
        "unverified_parameters": sorted(unverified_parameters),
        "exact_name_matching": True, "aliases_inferred": False,
        "compatibility_verified": compatible}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rig-profile", type=Path,
        help="Optional ALPHA rig-profile JSON to compare by exact control name")
    if argv is None:
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    args = parser.parse_args(argv)
    try:
        import bpy
    except ImportError:
        print("ERROR: run this script with Blender's Python runtime", file=sys.stderr)
        return 2
    report = inspect_objects(bpy.context.scene.objects)
    if args.rig_profile:
        try:
            profile = json.loads(args.rig_profile.read_text(encoding="utf-8"))
            report["profile_compatibility"] = compare_profile_controls(report, profile)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            print(f"ERROR: invalid rig profile: {exc}", file=sys.stderr)
            return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report["status"] != "STRUCTURE_PRESENT":
        return 1
    if args.rig_profile and not report["profile_compatibility"]["compatibility_verified"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
