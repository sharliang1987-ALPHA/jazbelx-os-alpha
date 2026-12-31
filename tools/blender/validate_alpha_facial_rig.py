"""Validate the ALPHA facial blockout/armature contract inside Blender.

This is a read-only validator. It never edits scene objects or source photographs.
Run:
  blender --background ALPHA_HEAD_BLOCKOUT_v0.1.blend --python tools/blender/validate_alpha_facial_rig.py
"""
from __future__ import annotations
import json

HEAD_OBJECT = "ALPHA_Head_Blockout_v0_1"
RIG_OBJECT = "ALPHA_Facial_Rig_v0_1"
REQUIRED_BONES = (
    "CTRL_head", "CTRL_jaw", "CTRL_eye_L", "CTRL_eye_R",
    "CTRL_brow_L", "CTRL_brow_R",
)
REQUIRED_SHAPE_KEYS = (
    "face_blink_L", "face_blink_R",
    "face_eye_squint_L", "face_eye_squint_R",
    "face_brow_raise_L", "face_brow_raise_R", "face_brow_furrow",
    "face_jaw_open", "face_lip_smile_L", "face_lip_smile_R",
    "face_lip_frown_L", "face_lip_frown_R",
    "face_lip_pucker", "face_lip_funnel",
    "face_cheek_raise_L", "face_cheek_raise_R",
)

def validate_contract(head_type, rig_type, bone_names, shape_key_names=(),
                      armature_modifier_targets=(), vertex_group_names=()):
    """Pure contract check; accepts plain Python values and is unit-testable."""
    errors = []
    if head_type != "MESH":
        errors.append("head_object_missing_or_not_mesh")
    if rig_type != "ARMATURE":
        errors.append("rig_object_missing_or_not_armature")
    bones = set(bone_names)
    missing_bones = [name for name in REQUIRED_BONES if name not in bones]
    if missing_bones:
        errors.append("missing_bones")
    keys = set(shape_key_names)
    missing_keys = [name for name in REQUIRED_SHAPE_KEYS if name not in keys]
    if missing_keys:
        errors.append("missing_shape_keys")
    if RIG_OBJECT not in set(armature_modifier_targets):
        errors.append("head_not_bound_to_rig_by_armature_modifier")
    groups = set(vertex_group_names)
    missing_groups = [name for name in REQUIRED_BONES if name not in groups]
    if missing_groups:
        errors.append("missing_vertex_groups")
    return {
        "status": "PASS" if not errors else "INCOMPLETE",
        "errors": errors,
        "missing_bones": missing_bones,
        "missing_shape_keys": missing_keys,
        "missing_vertex_groups": missing_groups,
        "armature_modifier_bound": RIG_OBJECT in set(armature_modifier_targets),
        "deformation_quality_verified": False,
        "identity_likeness_verified": False,
    }

def inspect_scene():
    import bpy
    head = bpy.data.objects.get(HEAD_OBJECT)
    rig = bpy.data.objects.get(RIG_OBJECT)
    head_type = head.type if head else None
    rig_type = rig.type if rig else None
    bone_names = [bone.name for bone in rig.data.bones] if rig and rig.type == "ARMATURE" else []
    shape_keys = []
    groups = []
    modifier_targets = []
    if head and head.type == "MESH":
        if head.data.shape_keys:
            shape_keys = [key.name for key in head.data.shape_keys.key_blocks]
        groups = [group.name for group in head.vertex_groups]
        for modifier in head.modifiers:
            if modifier.type == "ARMATURE" and modifier.object:
                modifier_targets.append(modifier.object.name)
    report = validate_contract(head_type, rig_type, bone_names, shape_keys,
                               modifier_targets, groups)
    report.update({
        "head_object": HEAD_OBJECT if head else None,
        "rig_object": RIG_OBJECT if rig else None,
        "bone_count": len(bone_names),
        "shape_key_count": len(shape_keys),
        "vertex_group_count": len(groups),
        "reference_images_modified": False,
        "read_only": True,
    })
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    inspect_scene()
