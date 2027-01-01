"""Read-only Blender topology inspection for ALPHA pelvis/thigh scaffold boundaries.

Inspects boundary-edge cycles on the existing torso and thigh scaffold objects.
It does not create, delete, weld, remesh, move, or approve any geometry.
"""
from __future__ import annotations
import json
from collections import defaultdict, deque

EXPECTED = {
    "ALPHA_TorsoPelvis_QuadScaffold_v0_1": {"boundary_loop_count": 2, "loop_sizes": [32, 32]},
    "ALPHA_Thigh_L_QuadScaffold_v0_1": {"boundary_loop_count": 2, "loop_sizes": [24, 24]},
    "ALPHA_Thigh_R_QuadScaffold_v0_1": {"boundary_loop_count": 2, "loop_sizes": [24, 24]},
}

def analyze_boundary_graph(edges):
    """Return connected boundary components and whether each is a simple cycle."""
    adjacency = defaultdict(set)
    for a, b in edges:
        if a == b:
            raise ValueError("boundary edge cannot be a self-loop")
        adjacency[a].add(b)
        adjacency[b].add(a)
    unseen = set(adjacency)
    components = []
    while unseen:
        seed = unseen.pop()
        queue = deque([seed])
        vertices = {seed}
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    vertices.add(neighbor)
                    queue.append(neighbor)
        degrees = [len(adjacency[v]) for v in vertices]
        edge_count = sum(len(adjacency[v]) for v in vertices) // 2
        components.append({
            "vertex_count": len(vertices),
            "edge_count": edge_count,
            "all_degree_two": all(degree == 2 for degree in degrees),
            "is_simple_cycle": len(vertices) >= 3 and all(degree == 2 for degree in degrees)
                               and edge_count == len(vertices),
            "vertices": sorted(vertices),
        })
    components.sort(key=lambda item: (item["vertex_count"], item["vertices"][0]))
    return components

def inspect_object(obj):
    import bmesh
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        boundary_edges = [edge for edge in bm.edges if len(edge.link_faces) == 1]
        edge_pairs = [(edge.verts[0].index, edge.verts[1].index) for edge in boundary_edges]
        components = analyze_boundary_graph(edge_pairs)
        return {
            "object": obj.name,
            "vertices": len(bm.verts),
            "edges": len(bm.edges),
            "faces": len(bm.faces),
            "boundary_edges": len(boundary_edges),
            "boundary_components": components,
            "all_boundaries_are_simple_cycles": all(c["is_simple_cycle"] for c in components),
        }
    finally:
        bm.free()

def inspect_scene():
    import bpy
    results = {}
    for name, expected in EXPECTED.items():
        obj = bpy.data.objects.get(name)
        if obj is None or obj.type != "MESH":
            results[name] = {"status": "MISSING_OR_NOT_MESH", "expected": expected}
            continue
        actual = inspect_object(obj)
        sizes = sorted(component["vertex_count"] for component in actual["boundary_components"])
        actual["expected"] = expected
        actual["loop_sizes_match"] = sizes == sorted(expected["loop_sizes"])
        actual["loop_count_match"] = len(actual["boundary_components"]) == expected["boundary_loop_count"]
        actual["status"] = "MATCH" if (
            actual["loop_sizes_match"] and actual["loop_count_match"]
            and actual["all_boundaries_are_simple_cycles"]
        ) else "REVIEW_REQUIRED"
        results[name] = actual
    report = {
        "status": "READ_ONLY_PELVIS_BOUNDARY_INSPECTION",
        "objects": results,
        "scaffold_objects_are_separate": len([name for name in EXPECTED if bpy.data.objects.get(name) is not None]) == len(EXPECTED),
        "integrated_bifurcation_patch_present": bpy.data.objects.get("ALPHA_PelvisToThigh_BifurcationPatch_v0_1") is not None,
        "geometry_modified": False,
        "mesh_welded": False,
        "anatomy_verified": False,
        "quad_topology_approved": False,
        "rig_ready": False,
        "note": "Boundary-cycle counts describe scaffold topology only; they do not establish anatomical fit, surface contact, or deformation quality."
    }
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    inspect_scene()
