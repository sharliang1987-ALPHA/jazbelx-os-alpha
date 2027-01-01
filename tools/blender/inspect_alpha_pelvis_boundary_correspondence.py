"""Read-only world-space correspondence report for ALPHA pelvis/thigh boundary loops.

Selects the lowest torso boundary and highest boundary on each thigh scaffold.
It reports geometric proximity only; it never welds or changes mesh data.
"""
from __future__ import annotations
import json
import math
from collections import defaultdict, deque

OBJECTS = {
    "pelvis": ("ALPHA_TorsoPelvis_QuadScaffold_v0_1", 32, "lowest"),
    "left_thigh": ("ALPHA_Thigh_L_QuadScaffold_v0_1", 24, "highest"),
    "right_thigh": ("ALPHA_Thigh_R_QuadScaffold_v0_1", 24, "highest"),
}


def ordered_cycle(edge_pairs):
    adjacency = defaultdict(set)
    for a, b in edge_pairs:
        if a == b:
            raise ValueError("self-loop boundary edge")
        adjacency[a].add(b)
        adjacency[b].add(a)
    if not adjacency or any(len(neighbors) != 2 for neighbors in adjacency.values()):
        raise ValueError("boundary component is not a simple degree-two cycle")
    start = min(adjacency)
    first = min(adjacency[start])
    order = [start, first]
    previous, current = start, first
    while True:
        candidates = adjacency[current] - {previous}
        if len(candidates) != 1:
            raise ValueError("boundary traversal is ambiguous")
        nxt = next(iter(candidates))
        if nxt == start:
            break
        if nxt in order:
            raise ValueError("boundary traversal repeats a vertex")
        order.append(nxt)
        previous, current = current, nxt
        if len(order) > len(adjacency):
            raise ValueError("boundary traversal did not close")
    if len(order) != len(adjacency):
        raise ValueError("boundary graph contains more than one cycle")
    return order


def vector_metrics(points):
    count = len(points)
    centroid = tuple(sum(p[i] for p in points) / count for i in range(3))
    perimeter = sum(math.dist(points[i], points[(i + 1) % count]) for i in range(count))
    bounds = [
        [min(p[i] for p in points), max(p[i] for p in points)]
        for i in range(3)
    ]
    # Newell normal gives a stable orientation descriptor for a planar-ish loop.
    nx = ny = nz = 0.0
    for a, b in zip(points, points[1:] + points[:1]):
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    magnitude = math.sqrt(nx * nx + ny * ny + nz * nz)
    normal = None if magnitude < 1e-10 else [nx / magnitude, ny / magnitude, nz / magnitude]
    return {
        "centroid_world": list(centroid),
        "bounds_world": bounds,
        "perimeter_world": perimeter,
        "mean_edge_length_world": perimeter / count,
        "normal_world": normal,
    }


def choose_loop(loops, mode):
    if not loops:
        raise ValueError("mesh has no boundary loops")
    return min(loops, key=lambda loop: loop["metrics"]["centroid_world"][2]) if mode == "lowest" else max(
        loops, key=lambda loop: loop["metrics"]["centroid_world"][2]
    )


def inspect_boundary_loops(obj):
    import bmesh
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        edges = [e for e in bm.edges if len(e.link_faces) == 1]
        adjacency = defaultdict(set)
        for edge in edges:
            a, b = edge.verts[0].index, edge.verts[1].index
            adjacency[a].add(b)
            adjacency[b].add(a)
        unseen = set(adjacency)
        loops = []
        while unseen:
            seed = unseen.pop()
            queue = deque([seed])
            component = {seed}
            while queue:
                cur = queue.popleft()
                for nxt in adjacency[cur]:
                    if nxt in unseen:
                        unseen.remove(nxt)
                        component.add(nxt)
                        queue.append(nxt)
            component_edges = [(a, b) for a in component for b in adjacency[a] if a < b]
            order = ordered_cycle(component_edges)
            points = []
            for index in order:
                co = obj.matrix_world @ obj.data.vertices[index].co
                points.append((float(co.x), float(co.y), float(co.z)))
            loops.append({"vertex_indices": order, "metrics": vector_metrics(points)})
        loops.sort(key=lambda item: item["metrics"]["centroid_world"][2])
        return loops
    finally:
        bm.free()


def inspect_scene():
    import bpy
    report = {"status": "READ_ONLY_BOUNDARY_CORRESPONDENCE", "selected_loops": {},
              "pairwise_centroid_distances_world": {}, "geometry_modified": False,
              "mesh_welded": False, "correspondence_approved": False,
              "anatomy_verified": False}
    selected = {}
    for key, (object_name, expected_count, mode) in OBJECTS.items():
        obj = bpy.data.objects.get(object_name)
        if obj is None or obj.type != "MESH":
            report["selected_loops"][key] = {"status": "MISSING_OBJECT", "object": object_name}
            continue
        try:
            loops = inspect_boundary_loops(obj)
            chosen = choose_loop(loops, mode)
            count = len(chosen["vertex_indices"])
            selected[key] = chosen
            report["selected_loops"][key] = {
                "status": "COUNT_MATCH" if count == expected_count else "COUNT_MISMATCH",
                "object": object_name, "selection_rule": mode,
                "boundary_loop_count_on_object": len(loops),
                "vertex_count": count, "expected_vertex_count": expected_count,
                **chosen["metrics"],
            }
        except ValueError as exc:
            report["selected_loops"][key] = {"status": "INVALID_BOUNDARY", "reason": str(exc)}
    keys = list(selected)
    for i, left in enumerate(keys):
        for right in keys[i + 1:]:
            a = selected[left]["metrics"]["centroid_world"]
            b = selected[right]["metrics"]["centroid_world"]
            report["pairwise_centroid_distances_world"][left + "__to__" + right] = math.dist(a, b)
    report["all_three_loops_available"] = len(selected) == 3
    report["next_gate"] = "Review loop vertex correspondence and surface gap before any patch construction."
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    inspect_scene()
