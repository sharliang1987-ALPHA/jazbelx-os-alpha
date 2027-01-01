"""Create a tangible blended pelvis/hip/thigh-root blockout in Blender.

This is a geometric blockout, not final quad retopology. A metaball field
produces one continuous surface across pelvis, hips, gluteal masses and upper
thigh roots. It deliberately does not touch the existing torso/limb objects.
"""
from __future__ import annotations
import json
import math

COLLECTION = "ALPHA_BODY_RETOPO_MESH"
OBJECT_NAME = "ALPHA_Pelvis_Hip_ThighRoot_Blockout_v0_1"

# center xyz, radii xyz. Provisional scene units, not centimeters.
ELLIPSOIDS = (
    ((0.00, 0.015, 3.06), (0.66, 0.365, 0.49)),   # pelvic girdle
    ((-0.43, 0.015, 3.02), (0.34, 0.35, 0.42)),  # left hip
    ((0.43, 0.015, 3.02), (0.34, 0.35, 0.42)),   # right hip
    ((-0.34, 0.205, 2.91), (0.37, 0.30, 0.35)), # left gluteal mass
    ((0.34, 0.205, 2.91), (0.37, 0.30, 0.35)),  # right gluteal mass
    ((0.00, -0.045, 2.79), (0.34, 0.29, 0.34)), # central groin bridge
    ((-0.34, 0.005, 2.56), (0.255, 0.245, 0.43)),# left upper thigh root
    ((0.34, 0.005, 2.56), (0.255, 0.245, 0.43)), # right upper thigh root
)

def validate_ellipsoids(items=ELLIPSOIDS):
    if len(items) < 6:
        raise ValueError("pelvis blockout requires pelvic, bilateral hip, gluteal and thigh-root volumes")
    for center, radii in items:
        if len(center) != 3 or len(radii) != 3:
            raise ValueError("each ellipsoid requires three center and radius values")
        if any(not isinstance(v, (int,float)) or not math.isfinite(v) for v in center+radii):
            raise ValueError("ellipsoid values must be finite")
        if any(v <= 0 for v in radii):
            raise ValueError("ellipsoid radii must be positive")
    return True

def build_in_blender():
    import bpy
    validate_ellipsoids()
    collection=bpy.data.collections.get(COLLECTION)
    if collection is None:
        collection=bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(collection)
    old=bpy.data.objects.get(OBJECT_NAME)
    if old is not None:
        bpy.data.objects.remove(old,do_unlink=True)

    meta=bpy.data.metaballs.new(OBJECT_NAME+"_Field")
    meta.resolution=0.035
    meta.render_resolution=0.025
    meta.threshold=0.62
    field=bpy.data.objects.new(OBJECT_NAME+"_Field",meta)
    collection.objects.link(field)
    for center,radii in ELLIPSOIDS:
        element=meta.elements.new()
        element.type='ELLIPSOID'
        element.co=center
        element.radius=1.0
        element.size_x=radii[0]
        element.size_y=radii[1]
        element.size_z=radii[2]
    bpy.context.view_layer.objects.active=field
    field.select_set(True)
    bpy.ops.object.convert(target='MESH')
    mesh_obj=bpy.context.object
    mesh_obj.name=OBJECT_NAME
    mesh_obj.data.name=OBJECT_NAME+"_Mesh"
    for polygon in mesh_obj.data.polygons:
        polygon.use_smooth=True
    mesh_obj["alpha_asset_stage"]="PROVISIONAL_BLENDED_PELVIS_BLOCKOUT"
    mesh_obj["connected_surface_blockout"]=True
    mesh_obj["quad_topology_approved"]=False
    mesh_obj["anatomy_verified"]=False
    mesh_obj["photo_calibrated"]=False
    mesh_obj["rig_ready"]=False
    mesh_obj["source_scaffolds_modified"]=False
    report={
        "status":"PROVISIONAL_PELVIS_BLOCKOUT_CREATED",
        "object":OBJECT_NAME,
        "vertices":len(mesh_obj.data.vertices),
        "polygons":len(mesh_obj.data.polygons),
        "polygon_types":sorted(set(len(p.vertices) for p in mesh_obj.data.polygons)),
        "surface":"single converted metaball surface",
        "source_scaffolds_modified":False,
        "source_photos_modified":False,
        "quad_topology_approved":False,
        "anatomy_verified":False,
        "photo_calibrated":False,
        "rig_ready":False,
        "next_step":"Inspect silhouette against front, side, rear and three-quarter reference views, then retopologize the blockout."
    }
    print(json.dumps(report,indent=2))
    return report

if __name__=="__main__":
    build_in_blender()
