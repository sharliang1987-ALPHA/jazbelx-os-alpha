"""Build a denser torso quad scaffold with chest volume integrated in its surface.

This creates a new separate provisional object. It does not replace, edit, or
weld the existing torso or limb scaffolds. Controls are normalized ara-character
parameters, not physical dimensions. The generated mesh is not final anatomy.
"""
from __future__ import annotations
import json
import math

from build_alpha_torso_quad_scaffold import RINGS as BASE_RINGS

COLLECTION = "ALPHA_BODY_RETOPO_MESH"
OBJECT_NAME = "ALPHA_IntegratedTorsoChest_QuadScaffold_v0_1"
VERTICAL_STEPS = 48
RADIAL_SEGMENTS = 64

def _unit(value, name):
    if not isinstance(value, (int, float)) or not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be a finite normalized value in [0, 1]")
    return float(value)

def validate_params(params):
    if not isinstance(params, dict):
        raise ValueError("params must be a dictionary")
    for key in ("breastSize", "breastFirmness"):
        _unit(params.get(key), key)
    modifiers = params.get("modifiers")
    if not isinstance(modifiers, dict):
        raise ValueError("modifiers must be a dictionary")
    _unit(modifiers.get("breast-volume-vert"), "breast-volume-vert")
    _unit(modifiers.get("breast/breast-point"), "breast/breast-point")
    return True

def _radii_at(z):
    ordered = sorted(BASE_RINGS, key=lambda item: item[0])
    if z < ordered[0][0] or z > ordered[-1][0]:
        raise ValueError("z outside base torso domain")
    for a, b in zip(ordered, ordered[1:]):
        if a[0] <= z <= b[0]:
            t = (z-a[0])/(b[0]-a[0])
            return a[1] + t*(b[1]-a[1]), a[2] + t*(b[2]-a[2])
    return ordered[-1][1], ordered[-1][2]

def build_geometry(params, vertical_steps=VERTICAL_STEPS, radial_segments=RADIAL_SEGMENTS):
    validate_params(params)
    if not isinstance(vertical_steps, int) or vertical_steps < 16:
        raise ValueError("vertical_steps must be an integer >= 16")
    if not isinstance(radial_segments, int) or radial_segments < 32:
        raise ValueError("radial_segments must be an integer >= 32")
    size = float(params["breastSize"])
    firmness = float(params["breastFirmness"])
    vertical = float(params["modifiers"]["breast-volume-vert"])
    point = float(params["modifiers"]["breast/breast-point"])
    # Shape amplitudes are dimensionless fractions of local torso depth.
    amplitude = 0.16 + 0.20*size
    width = 0.18 + 0.05*firmness
    center_z = 4.43 + (point-0.5)*0.12
    center_x = 0.265
    z_top, z_bottom = BASE_RINGS[0][0], BASE_RINGS[-1][0]
    vertices, faces = [], []
    for j in range(vertical_steps+1):
        z = z_top + (z_bottom-z_top)*j/vertical_steps
        rx, ry = _radii_at(z)
        vertical_falloff = math.exp(-((z-center_z)/0.245)**2)
        for i in range(radial_segments):
            angle = 2.0*math.pi*i/radial_segments
            c, s = math.cos(angle), math.sin(angle)
            x, y = rx*c, ry*s
            front = max(0.0, -s)**4
            lateral = sum(math.exp(-((x-sign*center_x)/width)**2) for sign in (-1.0, 1.0))
            displacement = ry*amplitude*(0.78+0.22*vertical)*vertical_falloff*lateral*front
            vertices.append((x, y-displacement, z))
    for j in range(vertical_steps):
        upper, lower = j*radial_segments, (j+1)*radial_segments
        for i in range(radial_segments):
            nxt = (i+1)%radial_segments
            faces.append((upper+i, upper+nxt, lower+nxt, lower+i))
    return vertices, faces

def build_in_blender(params):
    import bpy
    vertices, faces = build_geometry(params)
    collection = bpy.data.collections.get(COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(collection)
    old = bpy.data.objects.get(OBJECT_NAME)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    mesh = bpy.data.meshes.new(OBJECT_NAME+"_Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(OBJECT_NAME, mesh)
    collection.objects.link(obj)
    for poly in mesh.polygons:
        poly.use_smooth = True
    obj["alpha_asset_stage"] = "PROVISIONAL_INTEGRATED_TORSO_CHEST"
    obj["source_torso_modified"] = False
    obj["source_photos_modified"] = False
    obj["photo_dimensions_verified"] = False
    obj["anatomy_verified"] = False
    obj["quad_topology_approved"] = False
    obj["rig_ready"] = False
    report = {
        "status": "PROVISIONAL_INTEGRATED_TORSO_CHEST_CREATED",
        "object": OBJECT_NAME,
        "vertices": len(vertices),
        "quad_faces": len(faces),
        "source_torso_modified": False,
        "source_photos_modified": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    raise SystemExit("Import this module and call build_in_blender(params) with ara-character params.")
