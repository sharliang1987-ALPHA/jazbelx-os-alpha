"""Validate necessary count identities for an orientable all-quad pair-of-pants patch."""
from __future__ import annotations

def validate_counts(vertex_count, edge_count, face_count, boundary_sizes=(32,24,24)):
    boundary_count=len(boundary_sizes)
    boundary_vertices=sum(boundary_sizes)
    errors=[]
    if any(not isinstance(n,int) or n<3 for n in boundary_sizes):
        errors.append("each boundary loop must have at least three vertices")
    if len(set(boundary_sizes))==0:
        errors.append("at least one boundary loop is required")
    if vertex_count < boundary_vertices:
        errors.append("total vertices cannot be fewer than boundary vertices")
    if edge_count < 0 or face_count < 0:
        errors.append("edge and face counts must be non-negative")
    euler=vertex_count-edge_count+face_count
    boundary_edge_sum=boundary_vertices
    quad_edge_identity=(4*face_count == 2*(edge_count-boundary_edge_sum)+boundary_edge_sum)
    # Equivalent to 4F = 2E - B for a manifold surface with B boundary edges.
    quad_identity=(4*face_count == 2*edge_count-boundary_edge_sum)
    return {
        "valid_input":not errors,
        "errors":errors,
        "boundary_loop_count":boundary_count,
        "boundary_vertex_total":boundary_vertices,
        "euler_characteristic":euler,
        "expected_euler_characteristic":2-boundary_count,
        "all_quad_edge_incidence_identity":quad_identity,
        "pair_of_pants_count_contract":(
            not errors and boundary_count==3 and euler==-1 and quad_identity
        ),
        "interpretation":"Necessary combinatorial count checks only; not proof of a valid mesh, manifoldness, orientability, or anatomy."
    }

def minimum_quad_patch_counts(boundary_sizes=(32,24,24), interior_vertices=0):
    boundary_vertices=sum(boundary_sizes)
    if interior_vertices<0:
        raise ValueError("interior_vertices must be non-negative")
    # For chi=-1 and all quads: V=F+39 for B=80.
    # General derivation: E=2F+B/2 and V-E+F=-1.
    boundary_total=sum(boundary_sizes)
    if boundary_total%2:
        raise ValueError("quad boundary edge total must be even")
    face_count=2*interior_vertices+boundary_total//2-2
    vertex_count=boundary_total+interior_vertices
    edge_count=2*face_count+boundary_total//2
    return {"vertices":vertex_count,"edges":edge_count,"faces":face_count,
            "boundary_vertices":boundary_total,"interior_vertices":interior_vertices}
