"""Validate the ALPHA pelvis bifurcation flow graph specification."""
from collections import deque

REQUIRED_BOUNDARIES = {"pelvis_outer": 32, "thigh_left": 24, "thigh_right": 24}
REQUIRED_PATHS = [
 ["pelvis_outer","lower_abdominal_center","inguinal_left","groin_bridge","inner_thigh_left","thigh_left"],
 ["pelvis_outer","lower_abdominal_center","inguinal_right","groin_bridge","inner_thigh_right","thigh_right"],
 ["pelvis_outer","gluteal_left","outer_hip_left","thigh_left"],
 ["pelvis_outer","gluteal_right","outer_hip_right","thigh_right"],
]
REQUIRED_GATES = {"graph_connected","all_required_paths_verified","quad_layout_generated","manifold_verified","reference_review","deformation_review","approved"}

def validate_layout(data):
    errors=[]
    if not isinstance(data,dict): return {"valid":False,"errors":["layout must be an object"]}
    if data.get("stage")!="FLOW_LAYOUT_SPECIFICATION_ONLY": errors.append("stage must remain specification-only")
    if data.get("geometry_generated") is not False: errors.append("geometry must not be claimed as generated")
    if data.get("boundary_segment_counts")!=REQUIRED_BOUNDARIES: errors.append("boundary segment contract mismatch")
    graph=data.get("flow_graph",{})
    nodes=graph.get("nodes",[])
    edges=graph.get("edges",[])
    node_set=set(nodes)
    if len(node_set)!=len(nodes): errors.append("duplicate graph nodes")
    adjacency={n:set() for n in nodes}
    for edge in edges:
        if len(edge)!=2 or edge[0] not in node_set or edge[1] not in node_set:
            errors.append("edge references unknown node"); continue
        adjacency[edge[0]].add(edge[1]); adjacency[edge[1]].add(edge[0])
    if nodes:
        seen=set(); queue=deque([nodes[0]])
        while queue:
            n=queue.popleft()
            if n in seen: continue
            seen.add(n); queue.extend(adjacency[n]-seen)
        if seen!=node_set: errors.append("flow graph is disconnected")
    paths=graph.get("required_paths",[])
    for expected in REQUIRED_PATHS:
        if expected not in paths: errors.append("missing required flow path: "+" -> ".join(expected))
    for key in ("keep_boundary_loops_distinct","preserve_left_right_branching","central_bridge_must_have_two_sided_flow","avoid_poles_in_groin_fold","relocate_valence_transitions_to_low_curvature_zones","no_triangles_or_ngons_in_final_patch","no_automatic_vertex_coordinates"):
        if data.get("quad_flow_rules",{}).get(key) is not True: errors.append("quad flow rule missing: "+key)
    cal=data.get("coordinate_calibration",{})
    for key in ("front_reference_required","side_reference_required","rear_reference_required","three_quarter_reference_required"):
        if cal.get(key) is not True: errors.append("reference requirement missing: "+key)
    if cal.get("calibration_complete") is not False: errors.append("calibration must remain pending")
    gates=data.get("acceptance_gates",{})
    if not REQUIRED_GATES.issubset(gates): errors.append("acceptance gates incomplete")
    else:
        for key in REQUIRED_GATES:
            if gates[key] is not False: errors.append("acceptance gate must remain false: "+key)
    return {"valid":not errors,"errors":errors,"geometry_generated":False,"quad_layout_generated":False,"approved":False}
