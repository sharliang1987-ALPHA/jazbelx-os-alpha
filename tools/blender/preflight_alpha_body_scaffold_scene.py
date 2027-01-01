"""Read-only preflight of the ALPHA torso and thigh scaffold scene."""
from __future__ import annotations
import json
from inspect_alpha_pelvis_boundary_correspondence import OBJECTS, inspect_boundary_loops

def summarize_mesh_counts(vertex_count, edge_count, face_sizes):
    return {
        "vertices": int(vertex_count),
        "edges": int(edge_count),
        "faces": len(face_sizes),
        "quad_faces": sum(1 for n in face_sizes if n == 4),
        "non_quad_faces": sum(1 for n in face_sizes if n != 4),
    }

def inspect_object(obj, expected_boundary_vertices):
    import bmesh
    bm=bmesh.new()
    try:
        bm.from_mesh(obj.data)
        counts=summarize_mesh_counts(
            len(obj.data.vertices),len(obj.data.edges),
            [len(poly.vertices) for poly in obj.data.polygons])
        loops=inspect_boundary_loops(obj)
        world_corners=[obj.matrix_world @ __import__("mathutils").Vector(corner)
                       for corner in obj.bound_box]
        bounds=[[min(v[i] for v in world_corners),max(v[i] for v in world_corners)]
                for i in range(3)]
        boundary_counts=sorted(len(loop["vertex_indices"]) for loop in loops)
        return {
            "status":"PRESENT",
            "object":obj.name,
            "location_world":list(obj.matrix_world.translation),
            "dimensions_world":list(obj.dimensions),
            "bounds_world":bounds,
            "mesh_counts":counts,
            "boundary_loop_vertex_counts":boundary_counts,
            "expected_selected_boundary_vertices":expected_boundary_vertices,
            "modifier_types":[m.type for m in obj.modifiers],
            "scale":list(obj.scale),
            "rotation_euler":list(obj.rotation_euler),
            "has_non_manifold_edges":any(not e.is_manifold for e in bm.edges if not e.is_boundary),
            "has_loose_edges":any(len(e.link_faces)==0 for e in bm.edges),
        }
    finally:
        bm.free()

def inspect_scene():
    import bpy
    scene=bpy.context.scene
    report={
        "status":"READ_ONLY_SCENE_PREFLIGHT",
        "scene_unit_system":scene.unit_settings.system,
        "unit_scale_length":scene.unit_settings.scale_length,
        "objects":{},
        "all_required_objects_present":True,
        "geometry_modified":False,
        "transforms_applied":False,
        "mesh_welded":False,
        "anatomy_verified":False,
    }
    for key,(name,expected,mode) in OBJECTS.items():
        obj=bpy.data.objects.get(name)
        if obj is None or obj.type!="MESH":
            report["objects"][key]={"status":"MISSING","expected_object":name}
            report["all_required_objects_present"]=False
        else:
            report["objects"][key]=inspect_object(obj,expected)
    report["next_gate"]=(
        "Run boundary gap diagnostics only when all required objects are present; "
        "review world bounds and transforms before any topology operation."
    )
    print(json.dumps(report,indent=2,default=list))
    return report

if __name__=="__main__": inspect_scene()
