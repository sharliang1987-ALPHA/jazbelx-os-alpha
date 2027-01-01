"""Read-only topology audit for a future integrated ALPHA pelvis/thigh patch.

Run inside Blender. The inspector never edits the scene or mesh. It reports
combinatorial topology only; it cannot certify anatomical fit or deformation.
"""
from __future__ import annotations
import json
from collections import defaultdict, deque

EXPECTED_OBJECT = "ALPHA_PelvisToThigh_BifurcationPatch_v0_1"
EXPECTED_BOUNDARY_SIZES = [24, 24, 32]
EXPECTED_EULER_CHARACTERISTIC = -1


def analyze_mesh_topology(vertex_ids, edge_pairs, faces):
    vertices = set(vertex_ids)
    edges = {tuple(sorted(edge)) for edge in edge_pairs}
    face_list = [tuple(face) for face in faces]
    errors = []
    if any(a == b or a not in vertices or b not in vertices for a, b in edges):
        errors.append("invalid mesh edge")
    if any(len(set(face)) != len(face) or any(v not in vertices for v in face) for face in face_list):
        errors.append("invalid face vertex references")
    incidence = defaultdict(int)
    adjacency = {v: set() for v in vertices}
    for a, b in edges:
        adjacency[a].add(b)
        adjacency[b].add(a)
    for face in face_list:
        if len(face) < 3:
            errors.append("face has fewer than three vertices")
            continue
        for i, a in enumerate(face):
            b = face[(i + 1) % len(face)]
            incidence[tuple(sorted((a, b)))] += 1
    nonmanifold = sorted(edge for edge, count in incidence.items() if count > 2)
    boundary = [edge for edge, count in incidence.items() if count == 1]
    loose = sorted(edge for edge in edges if incidence[edge] == 0)
    components = []
    unseen = set(vertices)
    while unseen:
        seed = unseen.pop()
        queue = deque([seed])
        members = {seed}
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    members.add(neighbor)
                    queue.append(neighbor)
        components.append(members)
    boundary_adjacency = defaultdict(set)
    for a, b in boundary:
        boundary_adjacency[a].add(b)
        boundary_adjacency[b].add(a)
    boundary_components = []
    unseen_boundary = set(boundary_adjacency)
    while unseen_boundary:
        seed = unseen_boundary.pop()
        queue = deque([seed])
        members = {seed}
        while queue:
            current = queue.popleft()
            for neighbor in boundary_adjacency[current]:
                if neighbor in unseen_boundary:
                    unseen_boundary.remove(neighbor)
                    members.add(neighbor)
                    queue.append(neighbor)
        degree_two = all(len(boundary_adjacency[v]) == 2 for v in members)
        boundary_components.append({
            "vertex_count": len(members),
            "edge_count": sum(len(boundary_adjacency[v]) for v in members) // 2,
            "simple_cycle": degree_two and len(members) >= 3,
        })
    boundary_components.sort(key=lambda item: item["vertex_count"])
    chi = len(vertices) - len(edges) + len(face_list)
    boundary_count = len(boundary_components)
    genus_numerator = 2 - boundary_count - chi
    genus = genus_numerator // 2 if genus_numerator >= 0 and genus_numerator % 2 == 0 else None
    all_quads = all(len(face) == 4 for face in face_list)
    report = {
        "valid_input": not errors,
        "errors": errors,
        "vertex_count": len(vertices),
        "edge_count": len(edges),
        "face_count": len(face_list),
        "connected_component_count": len(components),
        "boundary_components": boundary_components,
        "boundary_loop_count": boundary_count,
        "boundary_sizes": sorted(item["vertex_count"] for item in boundary_components),
        "all_boundary_components_simple_cycles": all(item["simple_cycle"] for item in boundary_components),
        "all_faces_quads": all_quads,
        "nonmanifold_edge_count": len(nonmanifold),
        "loose_edge_count": len(loose),
        "euler_characteristic": chi,
        "orientable_genus_candidate": genus,
        "topology_contract_match": (
            not errors and len(components) == 1 and boundary_count == 3
            and sorted(item["vertex_count"] for item in boundary_components) == EXPECTED_BOUNDARY_SIZES
            and all(item["simple_cycle"] for item in boundary_components)
            and all_quads and not nonmanifold and not loose
            and chi == EXPECTED_EULER_CHARACTERISTIC and genus == 0
        ),
        "anatomy_verified": False,
        "deformation_verified": False,
        "approved": False,
    }
    return report


def analyze_face_orientation(faces):
    """Check whether face windings can be made globally consistent."""
    from validate_alpha_patch_orientability import analyze_orientability
    return analyze_orientability(faces)


def inspect_scene():
    import bpy
    obj = bpy.data.objects.get(EXPECTED_OBJECT)
    if obj is None or obj.type != "MESH":
        report = {"status": "PATCH_NOT_PRESENT", "object": EXPECTED_OBJECT,
                  "geometry_modified": False, "approved": False}
        print(json.dumps(report, indent=2))
        return report
    mesh = obj.data
    result = analyze_mesh_topology(
        [vertex.index for vertex in mesh.vertices],
        [(edge.vertices[0], edge.vertices[1]) for edge in mesh.edges],
        [tuple(poly.vertices) for poly in mesh.polygons],
    )
    orientation = analyze_face_orientation([tuple(poly.vertices) for poly in mesh.polygons])
    result["orientability_check"] = orientation
    result["orientability_verified"] = orientation["orientable"]
    result["topology_contract_match"] = result["topology_contract_match"] and orientation["orientable"]
    report = {"status": "READ_ONLY_PATCH_TOPOLOGY_INSPECTION", "object": obj.name,
              **result, "geometry_modified": False}
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    inspect_scene()
