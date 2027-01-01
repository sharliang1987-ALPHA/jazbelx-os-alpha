# ALPHA provisional scaffold root clearance

Block 31 — pure coordinate analysis.

The analyzer calls the existing pure-Python torso and limb geometry functions and compares the pelvis lower ring with each thigh's start ring. It uses generator coordinates and assumes identity object transforms, matching the builders' newly created objects.

Current result from the authored generator formulas:
- Pelvis boundary: 32 vertices.
- Each thigh root: 24 vertices.
- Minimum sampled vertex-to-vertex distance: approximately 0.199367 coordinate units on both sides.
- Mean of bidirectional nearest-vertex distances: approximately 0.364393 coordinate units on both sides.
- Maximum sampled nearest-vertex distance: approximately 0.877304 coordinate units on both sides.

These are sampled vertex distances, not exact continuous-surface distances. The large maximum also reflects comparing two differently shaped, differently sampled closed loops. The metrics are not centimeters and do not establish anatomical correctness. They show that the provisional pelvis and thigh boundary loops are spatially separate; a direct weld is not justified by these measurements.

The analysis does not read a Blender scene, apply transforms, resample or register boundaries, create a patch, or modify source photos. Actual scene transforms and Blender topology still require the scene preflight and visual inspection. No anatomy, topology, or rigging gate is approved.
