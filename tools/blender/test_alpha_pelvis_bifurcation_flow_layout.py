"""Tests for ALPHA pelvis bifurcation flow layout validator."""
from validate_alpha_pelvis_bifurcation_flow_layout import validate_layout
DATA = {
  "schema_version": "1.0",
  "asset": "ALPHA_PelvisBifurcationQuadFlowLayout",
  "stage": "FLOW_LAYOUT_SPECIFICATION_ONLY",
  "geometry_generated": false,
  "boundary_ids": [
    "pelvis_outer",
    "thigh_left",
    "thigh_right"
  ],
  "boundary_segment_counts": {
    "pelvis_outer": 32,
    "thigh_left": 24,
    "thigh_right": 24
  },
  "flow_graph": {
    "nodes": [
      "lower_abdominal_center",
      "inguinal_left",
      "inguinal_right",
      "groin_bridge",
      "inner_thigh_left",
      "inner_thigh_right",
      "gluteal_left",
      "gluteal_right",
      "outer_hip_left",
      "outer_hip_right",
      "pelvis_outer",
      "thigh_left",
      "thigh_right"
    ],
    "edges": [
      [
        "lower_abdominal_center",
        "inguinal_left"
      ],
      [
        "lower_abdominal_center",
        "inguinal_right"
      ],
      [
        "inguinal_left",
        "groin_bridge"
      ],
      [
        "inguinal_right",
        "groin_bridge"
      ],
      [
        "groin_bridge",
        "inner_thigh_left"
      ],
      [
        "groin_bridge",
        "inner_thigh_right"
      ],
      [
        "inner_thigh_left",
        "thigh_left"
      ],
      [
        "inner_thigh_right",
        "thigh_right"
      ],
      [
        "pelvis_outer",
        "gluteal_left"
      ],
      [
        "pelvis_outer",
        "gluteal_right"
      ],
      [
        "gluteal_left",
        "outer_hip_left"
      ],
      [
        "gluteal_right",
        "outer_hip_right"
      ],
      [
        "outer_hip_left",
        "thigh_left"
      ],
      [
        "outer_hip_right",
        "thigh_right"
      ],
      [
        "pelvis_outer",
        "lower_abdominal_center"
      ]
    ],
    "required_paths": [
      [
        "pelvis_outer",
        "lower_abdominal_center",
        "inguinal_left",
        "groin_bridge",
        "inner_thigh_left",
        "thigh_left"
      ],
      [
        "pelvis_outer",
        "lower_abdominal_center",
        "inguinal_right",
        "groin_bridge",
        "inner_thigh_right",
        "thigh_right"
      ],
      [
        "pelvis_outer",
        "gluteal_left",
        "outer_hip_left",
        "thigh_left"
      ],
      [
        "pelvis_outer",
        "gluteal_right",
        "outer_hip_right",
        "thigh_right"
      ]
    ]
  },
  "quad_flow_rules": {
    "keep_boundary_loops_distinct": true,
    "preserve_left_right_branching": true,
    "central_bridge_must_have_two_sided_flow": true,
    "avoid_poles_in_groin_fold": true,
    "relocate_valence_transitions_to_low_curvature_zones": true,
    "no_triangles_or_ngons_in_final_patch": true,
    "no_automatic_vertex_coordinates": true
  },
  "coordinate_calibration": {
    "front_reference_required": true,
    "side_reference_required": true,
    "rear_reference_required": true,
    "three_quarter_reference_required": true,
    "calibration_complete": false
  },
  "acceptance_gates": {
    "graph_connected": false,
    "all_required_paths_verified": false,
    "quad_layout_generated": false,
    "manifold_verified": false,
    "reference_review": false,
    "deformation_review": false,
    "approved": false
  }
}
def test_valid_layout(): assert validate_layout(DATA)["valid"] is True
def test_rejects_missing_right_gluteal_path():
 import copy
 d=copy.deepcopy(DATA); d["flow_graph"]["required_paths"].pop()
 assert validate_layout(d)["valid"] is False
def test_rejects_disconnected_graph():
 import copy
 d=copy.deepcopy(DATA); d["flow_graph"]["edges"]=[edge for edge in d["flow_graph"]["edges"] if "pelvis_outer" not in edge]
 assert validate_layout(d)["valid"] is False
def test_rejects_boundary_count_change():
 import copy
 d=copy.deepcopy(DATA); d["boundary_segment_counts"]["thigh_left"]=32
 assert validate_layout(d)["valid"] is False
def test_keeps_geometry_unbuilt():
 r=validate_layout(DATA)
 assert r["geometry_generated"] is False and r["approved"] is False
if __name__=="__main__":
 for t in (test_valid_layout,test_rejects_missing_right_gluteal_path,test_rejects_disconnected_graph,test_rejects_boundary_count_change,test_keeps_geometry_unbuilt): t()
 print("5 tests passed")
