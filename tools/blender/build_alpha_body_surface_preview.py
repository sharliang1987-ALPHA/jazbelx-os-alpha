"""Create a non-destructive fused surface preview from ALPHA body volumes.
Source ellipsoids remain untouched. The result is a voxel-remeshed intermediate,
not approved quad topology or a rig-ready anatomical skin.
Run in Blender after build_alpha_body_blockout.py.
"""
from __future__ import annotations
import json
import math

SOURCE_COLLECTION = "ALPHA_BODY_BLOCKOUT"
OUTPUT_COLLECTION = "ALPHA_BODY_SURFACE_PREVIEW"
OUTPUT_NAME = "ALPHA_Body_Surface_Preview_v0_1"
VOXEL_SIZE = 0.035
SMOOTH_FACTOR = 0.35
SMOOTH_ITERATIONS = 3

def validate_settings(voxel_size=VOXEL_SIZE, smooth_factor=SMOOTH_FACTOR,
                      smooth_iterations=SMOOTH_ITERATIONS):
    if not isinstance(voxel_size, (int, float)) or not math.isfinite(voxel_size) or voxel_size <= 0:
        raise ValueError("voxel_size must be finite and positive")
    if not isinstance(smooth_factor, (int, float)) or not math.isfinite(smooth_factor):
        raise ValueError("smooth_factor must be finite")
    if not 0.0 <= smooth_factor <= 1.0:
        raise ValueError("smooth_factor must be in [0, 1]")
    if not isinstance(smooth_iterations, int) or not 0 <= smooth_iterations <= 20:
        raise ValueError("smooth_iterations must be an integer in [0, 20]")
    return True

def build_surface_preview():
    import bpy
    validate_settings()
    source = bpy.data.collections.get(SOURCE_COLLECTION)
    if source is None:
        raise RuntimeError(f"Missing source collection: {SOURCE_COLLECTION}")
    sources = [obj for obj in source.objects if obj.type == "MESH" and obj.name.startswith("ALPHA_BODY_")]
    if len(sources) < 10:
        raise RuntimeError(f"Expected body volume meshes; found {len(sources)}")

    output = bpy.data.collections.get(OUTPUT_COLLECTION)
    if output is None:
        output = bpy.data.collections.new(OUTPUT_COLLECTION)
        bpy.context.scene.collection.children.link(output)
    old = bpy.data.objects.get(OUTPUT_NAME)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)

    duplicates = []
    for original in sources:
        duplicate = original.copy()
        duplicate.data = original.data.copy()
        duplicate.name = original.name + "_FUSION_SOURCE"
        output.objects.link(duplicate)
        duplicates.append(duplicate)

    bpy.ops.object.select_all(action="DESELECT")
    for obj in duplicates:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = duplicates[0]
    bpy.ops.object.join()
    fused = bpy.context.object
    fused.name = OUTPUT_NAME
    fused.data.name = OUTPUT_NAME + "_Mesh"

    remesh = fused.modifiers.new("ALPHA_Voxel_Surface_Fusion", "REMESH")
    remesh.mode = "VOXEL"
    remesh.voxel_size = VOXEL_SIZE
    remesh.use_smooth_shade = True
    bpy.context.view_layer.objects.active = fused
    bpy.ops.object.modifier_apply(modifier=remesh.name)

    if SMOOTH_ITERATIONS:
        smooth = fused.modifiers.new("ALPHA_Surface_Soften", "SMOOTH")
        smooth.factor = SMOOTH_FACTOR
        smooth.iterations = SMOOTH_ITERATIONS
        bpy.ops.object.modifier_apply(modifier=smooth.name)

    for polygon in fused.data.polygons:
        polygon.use_smooth = True
    fused["alpha_asset_stage"] = "FUSED_BODY_SURFACE_PREVIEW"
    fused["source_volumes_preserved"] = True
    fused["voxel_size"] = VOXEL_SIZE
    fused["quad_topology_approved"] = False
    fused["rig_ready"] = False
    report = {
        "status": "FUSED_SURFACE_PREVIEW_CREATED",
        "object": OUTPUT_NAME,
        "source_volume_count": len(sources),
        "vertices": len(fused.data.vertices),
        "faces": len(fused.data.polygons),
        "voxel_size": VOXEL_SIZE,
        "source_volumes_preserved": True,
        "quad_topology_approved": False,
        "rig_ready": False,
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    build_surface_preview()
