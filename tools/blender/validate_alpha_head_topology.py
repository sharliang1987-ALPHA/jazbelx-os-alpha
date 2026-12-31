"""Read-only topology preflight for the ALPHA head blockout.

Reports mesh integrity and whether a separately modeled jaw seam is present.
It does not cut, remesh, sculpt, or alter the mesh.
"""
from __future__ import annotations
import json

HEAD_OBJECT = "ALPHA_Head_Blockout_v0_1"

def analyze_topology(vertex_count, edge_face_counts, face_count, component_count):
    boundary_edges = sum(1 for count in edge_face_counts if count == 1)
    wire_edges = sum(1 for count in edge_face_counts if count == 0)
    nonmanifold_edges = sum(1 for count in edge_face_counts if count > 2)
    invalid_counts = any(count < 0 for count in edge_face_counts)
    errors = []
    if vertex_count <= 0 or face_count <= 0:
        errors.append("empty_mesh")
    if invalid_counts:
        errors.append("invalid_edge_face_count")
    if wire_edges:
        errors.append("wire_edges_present")
    if nonmanifold_edges:
        errors.append("nonmanifold_edges_present")
    if component_count != 1:
        errors.append("head_mesh_not_single_connected_component")
    return {
        "status": "PASS" if not errors else "FAIL",
        "vertex_count": vertex_count,
        "edge_count": len(edge_face_counts),
        "face_count": face_count,
        "boundary_edge_count": boundary_edges,
        "wire_edge_count": wire_edges,
        "nonmanifold_edge_count": nonmanifold_edges,
        "connected_component_count": component_count,
        "closed_surface": boundary_edges == 0 and wire_edges == 0 and nonmanifold_edges == 0,
        "errors": errors,
        "separate_jaw_topology_verified": False,
        "mouth_edge_loop_verified": False,
    }

def inspect_scene():
    import bpy
    from collections import defaultdict, deque
    head = bpy.data.objects.get(HEAD_OBJECT)
    if head is None or head.type != "MESH":
        report = {"status": "FAIL", "errors": ["head_mesh_missing"],
                  "separate_jaw_topology_verified": False}
        print(json.dumps(report, indent=2))
        return report
    mesh = head.data
    edge_face_counts = [len(edge.link_faces) for edge in mesh.edges]
    adjacency = defaultdict(set)
    for edge in mesh.edges:
        a, b = edge.vertices
        adjacency[a].add(b)
        adjacency[b].add(a)
    unseen = set(range(len(mesh.vertices)))
    components = 0
    while unseen:
        components += 1
        start = unseen.pop()
        queue = deque([start])
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
    report = analyze_topology(len(mesh.vertices), edge_face_counts, len(mesh.polygons), components)
    report.update({
        "object": HEAD_OBJECT,
        "jaw_seam_marker_present": bool(head.get("alpha_jaw_seam_defined", False)),
        "mouth_loop_marker_present": bool(head.get("alpha_mouth_loop_defined", False)),
        "jaw_topology_ready": False,
        "read_only": True,
        "reference_images_modified": False,
    })
    print(json.dumps(report, indent=2))
    return report

if __name__ == "__main__":
    inspect_scene()
