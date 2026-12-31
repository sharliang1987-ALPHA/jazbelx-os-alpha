# ALPHA body topology preflight v0.1

## Purpose
Read-only structural inspection of `ALPHA_Body_Surface_Preview_v0_1`. This gate checks mesh integrity and face classification before deliberate retopology work. It does not create or repair topology.

## Checks
- non-empty mesh;
- one connected component;
- no boundary, wire, or non-manifold edges;
- face counts reconcile;
- all faces are quads.

## Run
```bash
blender --background --python tools/blender/validate_alpha_body_topology.py
```

Pure contract tests:
```bash
python -m unittest discover -s tools/blender -p 'test_validate_alpha_body_topology.py'
```

## Important limitation
A closed, connected, all-quad mesh can still have poor anatomical edge flow. This preflight does not validate shoulder/axilla, elbow, wrist, spine, abdomen, hip/groin, knee, ankle, hand, or foot deformation loops. It does not establish likeness, skinning quality, rig readiness, or animation quality. The current voxel-remeshed preview is explicitly marked `quad_topology_approved=False` and `rig_ready=False`; this validator does not change those flags.

The next modeling stage must create deliberate quad flow and deformation loops, followed by visual inspection and deformation tests. No Blender execution is claimed by adding this script.
