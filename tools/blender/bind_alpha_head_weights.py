"""Bind provisional head blockout to head/jaw controls with smooth weights.

This deliberately weights only CTRL_head and CTRL_jaw. Eye/brow controls are
not weighted because the current scaffold lacks approved facial topology.
Run inside Blender after build_alpha_facial_rig.py.
"""
from __future__ import annotations
import json
from math import isfinite

HEAD_OBJECT = "ALPHA_Head_Blockout_v0_1"
RIG_OBJECT = "ALPHA_Facial_Rig_v0_1"
JAW_GROUP = "CTRL_jaw"
HEAD_GROUP = "CTRL_head"
JAW_START_Z = 0.62
JAW_FULL_Z = 0.90

def smoothstep(value):
    value = max(0.0, min(1.0, float(value)))
    return value * value * (3.0 - 2.0 * value)

def jaw_weight(z, start=JAW_START_Z, full=JAW_FULL_Z):
    if not all(isfinite(float(v)) for v in (z, start, full)) or full <= start:
        raise ValueError("Jaw weight range must be finite and full must exceed start")
    return smoothstep((full - float(z)) / (full - start))

def calculate_weights(vertices):
    result = []
    for vertex in vertices:
        if len(vertex) != 3 or not all(isfinite(float(v)) for v in vertex):
            raise ValueError("Every vertex must contain three finite coordinates")
        jaw = jaw_weight(vertex[2])
        result.append((1.0 - jaw, jaw))
    return result

def bind_scene():
    import bpy
    head = bpy.data.objects.get(HEAD_OBJECT)
    rig = bpy.data.objects.get(RIG_OBJECT)
    if head is None or head.type != "MESH":
        raise RuntimeError("Required head mesh is missing or not a mesh")
    if rig is None or rig.type != "ARMATURE":
        raise RuntimeError("Required facial armature is missing or invalid")
    if JAW_GROUP in head.vertex_groups or HEAD_GROUP in head.vertex_groups:
        raise RuntimeError("Target vertex groups already exist; refusing to overwrite")
    if any(mod.type == "ARMATURE" for mod in head.modifiers):
        raise RuntimeError("Head already has an Armature modifier; refusing to duplicate")

    vertices = [tuple(vertex.co) for vertex in head.data.vertices]
    weights = calculate_weights(vertices)
    head_group = head.vertex_groups.new(name=HEAD_GROUP)
    jaw_group = head.vertex_groups.new(name=JAW_GROUP)
    for index, (head_weight, jaw) in enumerate(weights):
        if head_weight > 0.0:
            head_group.add([index], head_weight, "REPLACE")
        if jaw > 0.0:
            jaw_group.add([index], jaw, "REPLACE")
    modifier = head.modifiers.new(name="ALPHA_Facial_Armature", type="ARMATURE")
    modifier.object = rig
    head[ "alpha_weights_stage" ] = "PROVISIONAL_HEAD_JAW_WEIGHTS"
    head[ "weighted_controls" ] = json.dumps([HEAD_GROUP, JAW_GROUP])
    head[ "eye_brow_weights_created" ] = False
    report = {
        "status": "PROVISIONAL_HEAD_JAW_BINDING_CREATED",
        "weighted_controls": [HEAD_GROUP, JAW_GROUP],
        "vertex_count": len(vertices),
        "armature_modifier": modifier.name,
        "eye_brow_weights_created": False,
        "deformation_quality_verified": False,
        "identity_likeness_verified": False,
        "reference_images_modified": False,
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    bind_scene()
