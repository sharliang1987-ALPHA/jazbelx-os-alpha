# ALPHA body retopology guides v0.1

## Purpose
Creates provisional curve rings to help place body retopology loops over the
existing body volume/surface preview. It is a non-destructive layout aid.

## Run order
1. Build the body volume blockout.
2. Build the fused body surface preview.
3. Run `blender --background <scene.blend> --python tools/blender/build_alpha_body_retopology_guides.py`.

## What is created
A separate `ALPHA_BODY_RETOPO_GUIDES` collection containing 17 cyclic curve
guides: torso/chest/waist/pelvis/neck rings and paired shoulder, elbow, wrist,
hip, knee and ankle guides. Each ring uses 32 points.

## Limitations
- Coordinates and radii are provisional scaffold values, not measurements from
  ALPHA's photographs or a calibrated body scan.
- Curves are not mesh edge loops and do not create a connected retopology mesh.
- No quad topology, anatomical flow, joint deformation, skinning or rig is approved.
- Hand/foot topology, shoulder/axilla transitions, groin flow and continuous
  torso-to-limb patches still require manual or specialized retopology.
- The script replaces only its own generated guide collection. It does not
  modify source body volumes or the fused preview.
- Blender execution and visual alignment have not yet been verified.

## Next acceptance step
Open the scene in Blender and align/adjust these guides against the preview from
front, side, back and three-quarter views. Only after that should a separate
retopology mesh be built and tested for connected quad flow and deformation.
