# ALPHA pelvis/thigh boundary loop export

Block 34 — extract real boundary coordinates before patch construction.

The exporter uses the existing read-only boundary inspector to select:
- the lowest boundary loop on the torso/pelvis scaffold (32 vertices),
- the highest boundary loop on the left thigh scaffold (24 vertices),
- the highest boundary loop on the right thigh scaffold (24 vertices).

It writes their ordered world-space coordinates and geometric descriptors to `alpha_pelvis_boundary_loops.json`. The JSON is a calibration input for subsequent registration and patch construction. Values remain Blender scene units until the scene unit scale is explicitly calibrated.

Run after building the scaffold scene:
`blender --background --python tools/blender/build_alpha_body_scaffold_scene.py`
`blender --background --python tools/blender/export_alpha_pelvis_boundary_loops.py`

The exporter stops if any expected object is missing or a selected loop has the wrong vertex count. It does not alter meshes, apply transforms, weld boundaries, resample vertices, or create a patch. It does not certify anatomical fit. The exported coordinates must be reviewed and registered before any patch generation.
