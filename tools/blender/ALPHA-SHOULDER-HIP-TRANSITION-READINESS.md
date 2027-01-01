# ALPHA shoulder/hip transition readiness — Block 19

## Purpose
Provide a read-only scene inventory gate before shoulder/axilla and hip/groin transition design. The check confirms that the torso/pelvis scaffold, the four corresponding guide curves, and the four upper-limb/thigh segment objects exist with expected Blender object types.

## Expected scene objects
- Torso/pelvis mesh: `ALPHA_TorsoPelvis_QuadScaffold_v0_1`
- Shoulder guides: `ALPHA_RETOPO_GUIDE_shoulder_L`, `ALPHA_RETOPO_GUIDE_shoulder_R`
- Hip guides: `ALPHA_RETOPO_GUIDE_hip_L`, `ALPHA_RETOPO_GUIDE_hip_R`
- Limb meshes: `ALPHA_ArmUpper_L_QuadScaffold_v0_1`, `ALPHA_ArmUpper_R_QuadScaffold_v0_1`, `ALPHA_Thigh_L_QuadScaffold_v0_1`, `ALPHA_Thigh_R_QuadScaffold_v0_1`

## What it validates
Object presence and Blender object type only. It does not evaluate mesh bounds, surface distances, boundary-loop vertex count/phase, normals, intersections, manifoldness, or anatomical fit.

## Safe behavior
The script only reads `bpy.data.objects` and collection presence. It does not create, delete, rename, move, or edit any object.

## Acceptance still outstanding
Run in Blender on the actual scene, inspect shoulder/axilla and hip/groin from front/side/back/three-quarter views, then measure boundary correspondence and design dedicated transition topology. No welding or rigging is authorized by this preflight.

Anatomy remains unverified; quad topology remains unapproved; rig readiness remains false.
