# ALPHA pelvis/thigh boundary correspondence

## Purpose
Produce a read-only world-space report for the three existing scaffold boundaries that are intended to meet at the pelvis-to-thigh transition.

## Selection rules
- Pelvis: lowest boundary cycle on `ALPHA_TorsoPelvis_QuadScaffold_v0_1`, expected 32 vertices.
- Left thigh: highest boundary cycle on `ALPHA_Thigh_L_QuadScaffold_v0_1`, expected 24 vertices.
- Right thigh: highest boundary cycle on `ALPHA_Thigh_R_QuadScaffold_v0_1`, expected 24 vertices.

Coordinates are transformed by each object's world matrix. The report includes loop centroid, axis-aligned bounds, perimeter, mean edge length, and a Newell normal. Pairwise centroid distances are also reported.

## Run
Run `inspect_alpha_pelvis_boundary_correspondence.py` inside Blender. It is read-only and does not weld, move, cap, or create geometry.

Pure-Python helper tests:
```bash
python -m unittest test_alpha_pelvis_boundary_correspondence.py
```

## Interpretation and limits
The selection rule identifies likely connection boundaries from the current scaffold construction convention; it does not prove anatomical correspondence. Centroid distance is not a surface-gap measurement and cannot establish that two loops can be joined without distortion. Loop vertex order is deterministic but not yet anatomically registered across objects. No resampling, rotation, scaling, welding, or patch generation is performed.

Before construction, inspect the report in Blender and verify that the selected cycles are the intended boundaries. Then establish explicit vertex-to-vertex correspondence, winding direction, and spatial fit using front, side, rear, and three-quarter references. All approval gates remain false.
