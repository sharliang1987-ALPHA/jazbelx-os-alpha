# ALPHA torso/pelvis quad scaffold v0.1

## Purpose
Create a separate, provisional quad loft spanning the neck transition, upper
chest, ribcage, under-chest, waist and pelvis. This is the first explicit quad
mesh scaffold in the body workflow.

## Generated geometry
- 6 horizontal rings, 32 vertices per ring;
- 192 vertices total;
- 160 quad faces;
- open top and bottom boundaries intentionally retained for later neck and
  pelvis/leg topology integration.

## Run
```bash
blender --background <scene.blend> --python tools/blender/build_alpha_torso_quad_scaffold.py
```

## Non-destructive behavior
The script creates/replaces only `ALPHA_TorsoPelvis_QuadScaffold_v0_1` inside
`ALPHA_BODY_RETOPO_MESH`. It does not modify the body blockout, voxel surface
preview, guides, head, face, or reference photographs.

## Limitations
Ring positions and radii are provisional scaffold coordinates. They are not
measured from ALPHA's photographs, and the loft is not guaranteed to fit the
current voxel surface. The mesh is a simple ring loft, not a complete anatomical
retopology: shoulder/axilla, back flow, groin, limb junctions, hands and feet
remain unbuilt. The open boundaries are intentional and will fail a closed-mesh
preflight until those transitions are connected. No rig or weights are created.

## Acceptance
Open in Blender and visually compare against the body surface from front, side,
back and three-quarter views. Adjust ring positions and radii before extending
topology into shoulders and legs. Do not approve quad flow or rig readiness until
deformation tests pass.
