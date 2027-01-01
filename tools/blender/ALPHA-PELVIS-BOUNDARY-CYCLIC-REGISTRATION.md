# ALPHA pelvis boundary cyclic registration

Block 27 — read-only geometric registration diagnostic.

The script selects the established pelvis and thigh root boundary loops, samples each closed polyline at 96 equal arc-length intervals, and searches cyclic phase plus winding direction to minimize pointwise RMS distance.

## What it reports
- Best cyclic phase and direction for pelvis-to-left-thigh and pelvis-to-right-thigh.
- RMS, maximum, and mean world-space point distances.
- Whether all three expected loops were available.

## Safety and interpretation
This is a diagnostic only. It does not translate, rotate, scale, reorder, weld, bridge, or modify any mesh. The best fit is not anatomical registration and does not prove that the boundaries should be joined. The thigh roots may remain spatially separated from the pelvis boundary. No Blender execution or mesh visual review is implied by this source addition.

## Run
`blender --background scene.blend --python tools/blender/register_alpha_pelvis_boundary_cycles.py`

Pure helper tests:
`python -m pytest tools/blender/test_register_alpha_pelvis_boundary_cycles.py`
