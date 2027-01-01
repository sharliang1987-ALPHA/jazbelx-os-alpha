# ALPHA limb quad scaffolds v0.1 — block 16

## Purpose
Create eight independent provisional quad tube segments: left/right upper arms,
forearms, thighs, and shins. Each segment is generated in a local frame
perpendicular to its centerline, so its cross-section follows the limb direction.

## Geometry
- 24 vertices per ring, two rings per segment.
- 48 vertices and 24 quad faces per segment.
- Both ends remain open intentionally.
- Eight segments total; no hands, feet, joint caps, or integrated shoulder/hip
  transition patches are created.
- Coordinates and radii are provisional scaffold values, not measurements from
  the canonical character photographs.

## Non-destructive boundary
Objects are created in `ALPHA_BODY_RETOPO_MESH` with unique names. Only an
existing object with the exact generated name is replaced. The body preview,
torso/pelvis scaffold, guide curves, head, face, and source photographs are not
modified.

## Limitations / acceptance
The segment meshes are separate shells and are not connected to the torso or
pelvis. Their open boundaries at shoulder, elbow, wrist, hip, knee, and ankle
are deliberate construction boundaries, not a manifold finished body. No
anatomical edge flow, joint deformation, or rig readiness is claimed. Before
joining them, align their boundary rings against the body surface in Blender,
design shoulder/axilla and groin transition patches, then run visual and pose
deformation reviews. All approval flags remain false.

## Run
Run `build_alpha_limb_quad_scaffolds.py` inside Blender. Run the unit tests with
Python's unittest from this directory. Blender execution and visual review are
separate acceptance steps.
