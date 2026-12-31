"""Read-only structural preflight for the ALPHA fused body surface.
Does not retopologize, modify, approve, or bind the mesh.
Run in Blender after build_alpha_body_surface_preview.py.
"""
from __future__ import annotations
import json

BODY_OBJECT = "ALPHA_Body_Surface_Preview_v0_1"

def validate_topology_counts(vertices, edges, faces, boundary_edges,
                             wire_edges, non_manifold_edges, components,
                             quad_faces, triangle_faces, ngon_faces):
    values = (vertices, edges, faces, boundary_edges, wire_edges,
              non_manifold_edges, components, quad_faces, triangle_faces, ngon_faces)
    if any(not isinstance(v, int) or v < 0 for v in values):
        raise ValueError("topology counts must be non-negative integers")
    if vertices == 0 or edges == 0 or faces == 0:
        return {"status": "FAIL_EMPTY_MESH", "reasons": ["mesh is empty"]}
    reasons = []
    if components != 1:
        reasons.append("mesh must have exactly one connected component")
    if wire_edges:
        reasons.append("wire edges are present")
    if non_manifold_edges:
        reasons.append("non-manifold edges are present")
    if boundary_edges:
        reasons.append("boundary edges are present")
    if quad_faces + triangle_faces + ngon_faces != faces:
        reasons.append("face classification does not sum to total faces")
    if triangle_faces or ngon_faces:
        reasons.append("mesh is not all-quads")
    return {"status": "PASS_STRUCTURAL_QUAD_PREFLIGHT" if not reasons else "FAIL_STRUCTURAL_PREFLIGHT",
            "reasons": reasons, "vertices": vertices, "edges": edges, "faces": faces,
            "boundary_edges": boundary_edges, "wire_edges": wire_edges,
            "non_manifold_edges": non_manifold_edges, "components": components,
            "quad_faces": quad_faces, "triangle_faces": triangle_faces, "ngon_faces": ngon_faces}

def inspect_body_mesh():
    import bpy
    import bmesh
    obj = bpy.data.objects.get(BODY_OBJECT)
    if obj is None or obj.type != "MESH":
        raise RuntimeError(f"Missing body mesh: {BODY_OBJECT}")
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        components = 0
        unseen = set(bm.verts)
        while unseen:
            components += 1
            seed = unseen.pop()
            stack = [seed]
            while stack:
                vert = stack.pop()
                for edge in vert.link_edges:
                    other = edge.other_vert(vert)
                    if other in unseen:
                        unseen.remove(other)
                        stack.append(other)
        result = validate_topology_counts(
            len(bm.verts), len(bm.edges), len(bm.faces),
            sum(e.is_boundary for e in bm.edges),
            sum(not e.is_wire and len(e.link_faces) == 0 for e in bm.edges),
            sum(not e.is_manifold for e in bm.edges),
            components,
            sum(len(f.verts) == 4 for f in bm.faces),
            sum(len(f.verts) == 3 for f in bm.faces),
            sum(len(f.verts) > 4 for f in bm.faces))
        result.update({
            "object": obj.name,
            "alpha_asset_stage": obj.get("alpha_asset_stage", "UNSPECIFIED"),
            "quad_topology_approved": bool(obj.get("quad_topology_approved", False)),
            "rig_ready": bool(obj.get("rig_ready", False)),
            "approval_note": "Structural checks do not establish anatomical edge flow or deformation quality."
        })
        print(json.dumps(result, indent=2))
        return result
    finally:
        bm.free()

if __name__ == "__main__":
    inspect_body_mesh()
