"""Create a minimal ALPHA facial control armature on an existing head blockout.
Run inside Blender after the head blockout exists. Bones are structural controls only;
no skin weights, constraints, shape keys, facial animation or likeness are claimed.
"""
from __future__ import annotations
import json

RIG_NAME = "ALPHA_Facial_Rig_v0_1"
HEAD_OBJECT = "ALPHA_Head_Blockout_v0_1"
BONE_SPECS = (
    ("CTRL_head", (0.0, 0.0, 1.30), (0.0, 0.0, 1.68), None),
    ("CTRL_jaw", (0.0, -0.02, 0.58), (0.0, -0.02, 0.88), "CTRL_head"),
    ("CTRL_eye_L", (-0.205, -0.38, 1.02), (-0.205, -0.38, 1.13), "CTRL_head"),
    ("CTRL_eye_R", (0.205, -0.38, 1.02), (0.205, -0.38, 1.13), "CTRL_head"),
    ("CTRL_brow_L", (-0.205, -0.34, 1.15), (-0.205, -0.34, 1.24), "CTRL_head"),
    ("CTRL_brow_R", (0.205, -0.34, 1.15), (0.205, -0.34, 1.24), "CTRL_head"),
)

def validate_bone_specs(specs=BONE_SPECS):
    names = set()
    for item in specs:
        if not isinstance(item, (tuple, list)) or len(item) != 4:
            raise ValueError("Each bone spec must contain name, head, tail, parent")
        name, head, tail, parent = item
        if not isinstance(name, str) or not name or name in names:
            raise ValueError("Bone names must be unique non-empty strings")
        if len(head) != 3 or len(tail) != 3:
            raise ValueError("Bone head and tail must be 3D coordinates")
        if any(not isinstance(v, (int, float)) for v in (*head, *tail)):
            raise ValueError("Bone coordinates must be numeric")
        if tuple(head) == tuple(tail):
            raise ValueError("Bone head and tail cannot be identical")
        if parent is not None and not isinstance(parent, str):
            raise ValueError("Parent must be a bone name or None")
        names.add(name)
    for _name, _head, _tail, parent in specs:
        if parent is not None and parent not in names:
            raise ValueError(f"Unknown parent bone: {parent}")
    return True

def build_rig():
    import bpy
    validate_bone_specs()
    head = bpy.data.objects.get(HEAD_OBJECT)
    if head is None or head.type != "MESH":
        raise RuntimeError(f"Required head mesh not found: {HEAD_OBJECT}")
    existing = bpy.data.objects.get(RIG_NAME)
    if existing is not None:
        raise RuntimeError(f"Rig already exists; refusing to replace: {RIG_NAME}")

    arm_data = bpy.data.armatures.new(RIG_NAME + "_Armature")
    rig = bpy.data.objects.new(RIG_NAME, arm_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    made = {}
    for name, head_pos, tail_pos, parent_name in BONE_SPECS:
        bone = arm_data.edit_bones.new(name)
        bone.head = head_pos
        bone.tail = tail_pos
        made[name] = bone
    for name, _head_pos, _tail_pos, parent_name in BONE_SPECS:
        if parent_name:
            made[name].parent = made[parent_name]
            made[name].use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.show_in_front = True
    rig["alpha_asset_stage"] = "STRUCTURAL_FACIAL_CONTROL_ARMATURE"
    rig["skin_weights_created"] = False
    rig["constraints_created"] = False
    rig["shape_keys_created"] = False
    rig["animation_verified"] = False
    head["facial_rig_object"] = RIG_NAME
    report = {
        "status": "FACIAL_ARMATURE_CREATED",
        "rig": RIG_NAME,
        "bones": [item[0] for item in BONE_SPECS],
        "bone_count": len(BONE_SPECS),
        "skin_weights_created": False,
        "constraints_created": False,
        "shape_keys_created": False,
        "animation_verified": False,
        "identity_likeness_verified": False,
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    build_rig()
