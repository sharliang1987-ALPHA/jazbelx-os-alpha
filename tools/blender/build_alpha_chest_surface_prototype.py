"""Build a separate provisional chest surface prototype for ALPHA.

The breast volume is a continuous displacement of a torso loft, not attached
spheres. All shape controls are supplied by the ara-character parameter mapping.
Coordinates and displacement amplitudes are construction placeholders, not
photo-measured dimensions or approved anatomy. The source torso is never edited.
"""
from __future__ import annotations
import json
import math

COLLECTION = "ALPHA_BODY_RETOPO_MESH"
OBJECT_NAME = "ALPHA_ChestSurface_Prototype_v0_1"
TORSO_RINGS = (
    (5.18, 0.20, 0.19),
    (4.88, 0.78, 0.30),
    (4.30, 0.72, 0.34),
    (3.92, 0.59, 0.31),
    (3.55, 0.55, 0.29),
    (2.95, 0.72, 0.36),
)
VERTICAL_STEPS = 24
RADIAL_SEGMENTS = 64

def _finite_unit(value, name):
    if not isinstance(value, (int, float)) or not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be a finite normalized value in [0, 1]")
    return float(value)

def validate_body_params(params):
    if not isinstance(params, dict):
        raise ValueError("params must be a dictionary")
    required = ("breastSize", "breastFirmness")
    for key in required:
        _finite_unit(params.get(key), key)
    modifiers = params.get("modifiers")
    if not isinstance(modifiers, dict):
        raise ValueError("modifiers must be a dictionary")
    _finite_unit(modifiers.get("breast-volume-vert"), "breast-volume-vert")
    _finite_unit(modifiers.get("breast/breast-point"), "breast/breast-point")
    return True

def _loft_radii(z):
    ordered = sorted(TORSO_RINGS, key=lambda item: item[0])
    if z < ordered[0][0] or z > ordered[-1][0]:
        raise ValueError("z outside torso loft domain")
    for a, b in zip(ordered, ordered[1:]):
        if a[0] <= z <= b[0]:
            t = (z-a[0])/(b[0]-a[0])
            return (a[1]+t*(b[1]-a[1]), a[2]+t*(b[2]-a[2]))
    return ordered[-1][1], ordered[-1][2]

def build_chest_surface_geometry(params, vertical_steps=VERTICAL_STEPS, radial_segments=RADIAL_SEGMENTS):
    """Return a closed-around quad loft with integrated, provisional front bulges.

    The breast displacement is a smooth analytic field on the front half of the
    torso surface. It is intentionally not a final anatomical measurement.
    """
    validate_body_params(params)
    if not isinstance(vertical_steps, int) or vertical_steps < 8:
        raise ValueError("vertical_steps must be an integer >= 8")
    if not isinstance(radial_segments, int) or radial_segments < 16:
        raise ValueError("radial_segments must be an integer >= 16")
    size = float(params["breastSize"])
    vertical = float(params["modifiers"]["breast-volume-vert"])
    point = float(params["modifiers"]["breast/breast-point"])
    # Provisional normalized shaping controls; not centimeters.
    amplitude_factor = 0.18 + 0.22 * size
    width = 0.19 + 0.045 * float(params["breastFirmness"])
    center_z = 4.43 + (point - 0.5) * 0.12
    center_x = 0.265
    vertices = []
    faces = []
    z_top, z_bottom = TORSO_RINGS[0][0], TORSO_RINGS[-1][0]
    for j in range(vertical_steps + 1):
        z = z_top + (z_bottom-z_top) * j / vertical_steps
        rx, ry = _loft_radii(z)
        for i in range(radial_segments):
            angle = 2.0 * math.pi * i / radial_segments
            c, s = math.cos(angle), math.sin(angle)
            x = rx * c
            y = ry * s
            front_weight = max(0.0, -s) ** 4
            vertical_falloff = math.exp(-((z-center_z)/0.245)**2)
            side_bulge = 0.0
            for sign in (-1.0, 1.0):
                side_bulge += math.exp(-((x-sign*center_x)/width)**2)
            bulge = ry * amplitude_factor * (0.78 + 0.22*vertical) * vertical_falloff * side_bulge
            vertices.append((x, y - front_weight*bulge, z))
    for j in range(vertical_steps):
        row = j * radial_segments
        nxt_row = (j+1) * radial_segments
        for i in range(radial_segments):
            nxt = (i+1) % radial_segments
            faces.append((row+i, row+nxt, nxt_row+nxt, nxt_row+i))
    return vertices, faces

def build_chest_surface(params):
    import bpy
    vertices, faces = build_chest_surface_geometry(params)
    collection = bpy.data.collections.get(COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(collection)
    old = bpy.data.objects.get(OBJECT_NAME)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)
    mesh = bpy.data.meshes.new(OBJECT_NAME + "_Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(OBJECT_NAME, mesh)
    collection.objects.link(obj)
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    obj["alpha_asset_stage"] = "PROVISIONAL_INTEGRATED_CHEST_SURFACE"
    obj["source_torso_modified"] = False
    obj["source_photos_modified"] = False
    obj["dimensions_photo_verified"] = False
    obj["anatomy_verified"] = False
    obj["surface_topology_approved"] = False
    obj["rig_ready"] = False
    report = {
        "status": "PROVISIONAL_CHEST_SURFACE_CREATED",
        "object": OBJECT_NAME,
        "vertices": len(vertices),
        "quad_faces": len(faces),
        "breast_volumes": "continuous_front_surface_displacement",
        "source_torso_modified": False,
        "photo_dimensions_verified": False,
        "anatomy_verified": False,
        "surface_topology_approved": False,
        "rig_ready": False,
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    raise SystemExit("Import this module and call build_chest_surface(params) with the ara-character params.")
