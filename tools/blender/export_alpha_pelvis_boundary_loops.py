"""Export the three selected ALPHA boundary loops as world-space JSON.

Run inside Blender after build_alpha_body_scaffold_scene.py. Read-only with
respect to all Blender objects and source photographs.
"""
from __future__ import annotations
import json
from pathlib import Path
from inspect_alpha_pelvis_boundary_correspondence import OBJECTS, inspect_boundary_loops, choose_loop

def export_boundary_loops(output_path="alpha_pelvis_boundary_loops.json"):
    import bpy
    payload={
        "schema_version":"1.0",
        "asset":"ALPHA_PelvisThighBoundaryLoopExport",
        "coordinate_space":"world",
        "units":"Blender scene units; not centimeters unless scene scale is calibrated",
        "source_objects":{},
        "loops":{},
        "export_is_read_only":True,
        "anatomy_verified":False,
        "correspondence_approved":False,
    }
    for key,(name,expected,mode) in OBJECTS.items():
        obj=bpy.data.objects.get(name)
        if obj is None or obj.type!="MESH":
            raise RuntimeError("Required mesh missing: "+name)
        loops=inspect_boundary_loops(obj)
        chosen=choose_loop(loops,mode)
        indices=chosen["vertex_indices"]
        if len(indices)!=expected:
            raise RuntimeError(f"{key} boundary has {len(indices)} vertices; expected {expected}")
        points=[]
        for index in indices:
            co=obj.matrix_world @ obj.data.vertices[index].co
            points.append([float(co.x),float(co.y),float(co.z)])
        payload["source_objects"][key]=name
        payload["loops"][key]={
            "expected_vertex_count":expected,
            "vertex_indices":indices,
            "points_world":points,
            "metrics":chosen["metrics"],
        }
    path=Path(bpy.path.abspath(output_path))
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(payload,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps({"status":"BOUNDARY_LOOPS_EXPORTED","path":str(path),
                      "counts":{k:len(v["points_world"]) for k,v in payload["loops"].items()},
                      "mesh_modified":False,"anatomy_verified":False},indent=2))
    return payload

if __name__=="__main__":
    export_boundary_loops()
