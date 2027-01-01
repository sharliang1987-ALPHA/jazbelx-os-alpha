"""Validate necessary count identities for an orientable all-quad pair-of-pants patch."""
from __future__ import annotations

def validate_counts(vertex_count, edge_count, face_count, boundary_sizes=(32,24,24)):
    errors=[]
    if not boundary_sizes:
        errors.append("at least one boundary loop is required")
    if any(not isinstance(n,int) or isinstance(n,bool) or n<3 for n in boundary_sizes):
        errors.append("each boundary loop must have at least three integer vertices")
    if any(not isinstance(n,int) or isinstance(n,bool) or n<0 for n in (vertex_count,edge_count,face_count)):
        errors.append("vertex, edge, and face counts must be non-negative integers")
    if errors:
        return {
            "valid_input":False,"errors":errors,
            "boundary_loop_count":len(boundary_sizes),
            "boundary_vertex_total":None,
            "euler_characteristic":None,
            "expected_euler_characteristic":2-len(boundary_sizes),
            "all_quad_edge_incidence_identity":False,
            "pair_of_pants_count_contract":False,
            "interpretation":"Invalid count inputs; no topology conclusion."
        }
    boundary_count=len(boundary_sizes)
    boundary_vertices=sum(boundary_sizes)
    if vertex_count < boundary_vertices:
        errors.append("total vertices cannot be fewer than boundary vertices")
    euler=vertex_count-edge_count+face_count
    boundary_edge_sum=boundary_vertices
    # For an all-quad manifold patch: 4F = 2E - B.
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
    # For chi=-1 and all quads: E=2F+B/2 and V=F+B/2-1.
    boundary_total=sum(boundary_sizes)
    if boundary_total%2:
        raise ValueError("quad boundary edge total must be even")
    face_count=interior_vertices+boundary_total//2+1
    vertex_count=boundary_total+interior_vertices
    edge_count=2*face_count+boundary_total//2
    return {"vertices":vertex_count,"edges":edge_count,"faces":face_count,
            "boundary_vertices":boundary_total,"interior_vertices":interior_vertices}
