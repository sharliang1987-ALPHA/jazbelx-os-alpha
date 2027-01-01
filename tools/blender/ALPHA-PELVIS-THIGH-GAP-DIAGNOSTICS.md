# ALPHA pelvis/thigh gap and orientation diagnostics

Block 28 — read-only boundary proximity report.

This tool measures axis-aligned bounding-box separation, centroid distance, sampled nearest-point distances (including a sampled symmetric Hausdorff distance), and the dot product of boundary normals for pelvis-to-thigh pairs.

It does not transform, reorder, weld, bridge, or otherwise modify mesh data. A zero bounding-box gap only means the boxes touch or overlap; it does not prove the surfaces contact. Sampled nearest distances are approximations and do not establish anatomical correspondence. No patch is created and no anatomical approval is granted.

Run inside Blender:
`blender --background scene.blend --python tools/blender/diagnose_alpha_pelvis_thigh_boundary_gaps.py`

Pure helper tests:
`python -m pytest tools/blender/test_diagnose_alpha_pelvis_thigh_boundary_gaps.py`
