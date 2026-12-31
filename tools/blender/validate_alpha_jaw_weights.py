"""Read-only diagnostics for provisional ALPHA head/jaw skin weights.

Run in Blender after bind_alpha_head_weights.py. This checks weight integrity,
modifier target, and jaw-parent structure; it does not test visible deformation.
"""
from __future__ import annotations
import json
from math import isfinite

HEAD_OBJECT = "ALPHA_Head_Blockout_v0_1"
RIG_OBJECT = "ALPHA_Facial_Rig_v0_1"
HEAD_GROUP = "CTRL_head"
JAW_GROUP = "CTRL_jaw"
TOLERANCE = 1e-5

def validate_vertex_weights(records, tolerance=TOLERANCE):
    errors = []
    checked = 0
    for index, pair in enumerate(records):
        if len(pair) != 2:
            errors.append({"vertex": index, "reason": "weight_pair_required"})
            continue
        head, jaw = pair
        if not all(isfinite(float(v)) for v in (head, jaw)):
            errors.append({"vertex": index, "reason": "non_finite_weight"})
            continue
        if min(head, jaw) < -tolerance or max(head, jaw) > 1.0 + tolerance:
            errors.append({"vertex": index, "reason": "weight_out_of_range"})
            continue
        if abs((head + jaw) - 1.0) > tolerance:
            errors.append({"vertex": index, "reason": "weights_not_normalized"})
            continue
        checked += 1
    return {"status": "PASS" if not errors and checked else "FAIL",
            "checked_vertices": checked, "error_count": len(errors), "errors": errors}

def inspect_scene():
    import bpy
    head = bpy.data.objects.get(HEAD_OBJECT)
    rig = bpy.data.objects.get(RIG_OBJECT)
    errors = []
    if head is None or head.type != "MESH":
        errors.append("head_mesh_missing")
    if rig is None or rig.type != "ARMATURE":
        errors.append("facial_armature_missing")
    if errors:
        report = {"status": "FAIL", "errors": errors, "visible_deformation_verified": False}
        print(json.dumps(report, indent=2))
        return report

    group_map = {group.name: group.index for group in head.vertex_groups}
    for name in (HEAD_GROUP, JAW_GROUP):
        if name not in group_map:
            errors.append("missing_vertex_group:" + name)
    modifier_ok = any(mod.type == "ARMATURE" and mod.object == rig for mod in head.modifiers)
    if not modifier_ok:
        errors.append("armature_modifier_target_mismatch")
    jaw = rig.data.bones.get(JAW_GROUP)
    if jaw is None:
        errors.append("jaw_bone_missing")
    elif jaw.parent is None or jaw.parent.name != HEAD_GROUP:
        errors.append("jaw_parent_must_be_CTRL_head")
    elif (jaw.head_local - jaw.tail_local).length <= 1e-8:
        errors.append("jaw_bone_zero_length")

    records = []
    if all(name in group_map for name in (HEAD_GROUP, JAW_GROUP)):
        for vertex in head.data.vertices:
            values = {group_map[HEAD_GROUP]: 0.0, group_map[JAW_GROUP]: 0.0}
            for assignment in vertex.groups:
                if assignment.group in values:
                    values[assignment.group] = assignment.weight
            records.append((values[group_map[HEAD_GROUP]], values[group_map[JAW_GROUP]]))
        weight_report = validate_vertex_weights(records)
    else:
        weight_report = {"status": "NOT_RUN", "checked_vertices": 0, "errors": []}
    if weight_report["status"] != "PASS":
        errors.append("vertex_weight_integrity_failed")
    report = {
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
        "vertex_weight_integrity": weight_report,
        "armature_modifier_bound": modifier_ok,
        "jaw_parent": jaw.parent.name if jaw and jaw.parent else None,
        "visible_deformation_verified": False,
        "jaw_articulation_ready": False,
        "reason": "The current continuous coarse head mesh has no separated jaw topology or approved mouth edge loops.",
        "reference_images_modified": False,
        "read_only": True,
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    inspect_scene()
