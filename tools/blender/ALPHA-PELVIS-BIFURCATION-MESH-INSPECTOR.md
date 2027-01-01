# ALPHA pelvis bifurcation mesh inspector

## Purpose
A read-only Blender inspector for the future integrated pelvis-to-two-thigh patch. It checks the actual mesh datablock rather than inferring topology from the flow graph.

## Contract checked
- One connected mesh component.
- Exactly three simple boundary cycles with 32, 24 and 24 vertices.
- Quad-only faces.
- No edge incident to more than two faces.
- No loose edges.
- Euler characteristic -1 and genus-zero candidate for a connected orientable surface with three boundaries.

The genus value is a combinatorial candidate. The script does not independently prove orientability; Blender mesh face winding and manifold review remain necessary.

## Use
Run `inspect_alpha_pelvis_bifurcation_mesh.py` in Blender's scripting environment after an object named `ALPHA_PelvisToThigh_BifurcationPatch_v0_1` exists. If it does not exist, the script reports `PATCH_NOT_PRESENT`. It never creates or modifies geometry.

Run the pure-Python tests with:
```bash
python -m unittest test_alpha_pelvis_bifurcation_mesh.py
```

## Limits
This inspector does not generate the patch, place vertices, weld boundaries, calibrate anatomy, evaluate skinning, or approve the model. A topology-contract match is not anatomical approval. Front, side, rear and three-quarter reference calibration and deformation review remain mandatory.
