"""Create a parametric full-body volume blockout for ALPHA (body only).
The head is intentionally excluded. This is a rig-preparation scaffold, not final topology.
Run: blender --background --python tools/blender/build_alpha_body_blockout.py
"""
from __future__ import annotations
import json
import math

PROFILE = {
    "name": "Alpha",
    "source": "Alpha.ara-character.json",
    "version": 1,
    "muscle": 0.70,
    "weight": 0.40,
    "height": 0.50,
    "proportions": 0.70,
    "upper_leg_fat": 0.32,
    "upper_leg_muscle": 0.44,
    "lower_leg_fat": 0.32,
    "lower_leg_muscle": 0.41,
    "hip_depth": 0.50,
    "buttocks_volume": 0.58,
}
COLLECTION = "ALPHA_BODY_BLOCKOUT"
PREFIX = "ALPHA_BODY_"

def validate_profile(profile=PROFILE):
    required = ("muscle", "weight", "height", "proportions",
                "upper_leg_fat", "upper_leg_muscle",
                "lower_leg_fat", "lower_leg_muscle",
                "hip_depth", "buttocks_volume")
    for key in required:
        value = profile.get(key)
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number")
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"{key} must be normalized to [0, 1]")
    return True

def derive_dimensions(profile=PROFILE):
    validate_profile(profile)
    muscle = profile["muscle"]
    weight = profile["weight"]
    proportions = profile["proportions"]
    leg_muscle = (profile["upper_leg_muscle"] + profile["lower_leg_muscle"]) / 2
    return {
        "shoulder_width": 0.78 + 0.20 * proportions + 0.12 * muscle,
        "chest_width": 0.64 + 0.13 * proportions + 0.10 * weight,
        "waist_width": 0.48 + 0.14 * weight,
        "hip_width": 0.62 + 0.18 * weight + 0.08 * profile["buttocks_volume"],
        "torso_depth": 0.30 + 0.12 * weight + 0.06 * muscle,
        "upper_arm_radius": 0.105 + 0.045 * muscle,
        "forearm_radius": 0.085 + 0.035 * muscle,
        "thigh_radius": 0.17 + 0.07 * leg_muscle + 0.035 * profile["upper_leg_fat"],
        "calf_radius": 0.105 + 0.055 * profile["lower_leg_muscle"] + 0.025 * profile["lower_leg_fat"],
        "hip_depth": 0.30 + 0.12 * profile["hip_depth"],
        "height_scale": 0.90 + 0.20 * profile["height"],
    }

def build_scene():
    import bpy
    from mathutils import Vector
    dims = derive_dimensions()
    collection = bpy.data.collections.get(COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(collection)

    # Rebuild only this generator's collection; do not touch head, face, or references.
    for obj in list(collection.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    def ellipsoid(name, location, scale, segments=24, rings=16):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=rings,
                                             location=location)
        obj = bpy.context.object
        obj.name = PREFIX + name
        obj.scale = scale
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        for polygon in obj.data.polygons:
            polygon.use_smooth = True
        for current in list(obj.users_collection):
            current.objects.unlink(obj)
        collection.objects.link(obj)
        obj["alpha_asset_stage"] = "BODY_VOLUME_BLOCKOUT"
        obj["topology_final"] = False
        return obj

    # Z axis is vertical; front of the character is -Y. Neutral A-pose.
    ellipsoid("Pelvis", (0.0, 0.015, 2.95), (dims["hip_width"], dims["hip_depth"], 0.43))
    ellipsoid("Torso_Lower", (0.0, 0.015, 3.55), (dims["waist_width"], dims["torso_depth"], 0.58))
    ellipsoid("Torso_Chest", (0.0, 0.005, 4.28), (dims["chest_width"], dims["torso_depth"] * 1.04, 0.68))
    ellipsoid("Shoulder_Mass", (0.0, 0.0, 4.88), (dims["shoulder_width"], 0.30, 0.24))
    ellipsoid("Neck", (0.0, 0.0, 5.20), (0.19, 0.19, 0.34))

    for side, sign in (("L", -1.0), ("R", 1.0)):
        shoulder = (sign * dims["shoulder_width"] * 0.78, 0.0, 4.83)
        elbow = (sign * 1.10, 0.0, 4.42)
        wrist = (sign * 1.48, -0.005, 4.02)
        hand = (sign * 1.58, -0.025, 3.88)
        ellipsoid(f"UpperArm_{side}", ((shoulder[0]+elbow[0])/2, 0.0, (shoulder[2]+elbow[2])/2),
                  (dims["upper_arm_radius"], dims["upper_arm_radius"], 0.31))
        ellipsoid(f"Elbow_{side}", elbow, (0.105, 0.105, 0.11))
        ellipsoid(f"Forearm_{side}", ((elbow[0]+wrist[0])/2, -0.005, (elbow[2]+wrist[2])/2),
                  (dims["forearm_radius"], dims["forearm_radius"], 0.29))
        ellipsoid(f"Hand_{side}", hand, (0.105, 0.055, 0.16))

        hip = (sign * 0.34, 0.02, 2.78)
        knee = (sign * 0.36, 0.0, 1.55)
        ankle = (sign * 0.37, 0.0, 0.35)
        ellipsoid(f"Thigh_{side}", ((hip[0]+knee[0])/2, 0.02, (hip[2]+knee[2])/2),
                  (dims["thigh_radius"], dims["thigh_radius"] * 0.92, 0.72))
        ellipsoid(f"Knee_{side}", knee, (0.14, 0.14, 0.16))
        ellipsoid(f"Calf_{side}", ((knee[0]+ankle[0])/2, 0.0, (knee[2]+ankle[2])/2),
                  (dims["calf_radius"], dims["calf_radius"], 0.66))
        ellipsoid(f"Foot_{side}", (sign * 0.37, -0.15, 0.16), (0.14, 0.30, 0.14))

    # Apply the normalized height control uniformly along the vertical axis.
    height_scale = dims["height_scale"]
    for obj in collection.objects:
        obj.location.z *= height_scale
        obj.scale.z *= height_scale

    # Metadata makes the source and current limitations explicit.
    for obj in collection.objects:
        obj["profile_source"] = PROFILE["source"]
        obj["profile_version"] = PROFILE["version"]
        obj["body_only"] = True
    report = {
        "status": "BODY_VOLUME_BLOCKOUT_CREATED",
        "collection": COLLECTION,
        "object_count": len(collection.objects),
        "profile_source": PROFILE["source"],
        "body_only": True,
        "head_created": False,
        "final_quad_topology": False,
        "rig_created": False,
        "identity_or_anatomy_verified": False,
        "dimensions": dims,
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    build_scene()
