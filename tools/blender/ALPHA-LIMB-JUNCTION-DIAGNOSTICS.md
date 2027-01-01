# ALPHA limb junction diagnostics v0.1 — block 17

## Scope
Read-only parameter checks for the four paired segment boundaries at left/right
elbows and knees. It compares the previous segment's end center/radius with the
next segment's start center/radius and reports the angle between centerline
directions.

## What it establishes
- Whether the provisional endpoint centers coincide within tolerance.
- Whether endpoint radii match within tolerance.
- The nominal bend angle between the two segment centerlines.

## What it does not establish
Matching endpoint parameters do not mean that the boundary rings are coplanar
or have matching vertex phase. The shells are not welded. This tool does not
validate shoulder-to-torso or thigh-to-pelvis attachment, anatomy, manifold
topology, joint deformation, or rig readiness. It does not modify Blender data.

## Run
Run `python -m unittest test_alpha_limb_junctions.py` from `tools/blender`.
The diagnostic can be run with `python validate_alpha_limb_junctions.py`.
