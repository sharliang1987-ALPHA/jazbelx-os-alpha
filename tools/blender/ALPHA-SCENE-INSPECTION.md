# ALPHA Blender scene inspection v0.2

## Purpose
The inspector performs a read-only inventory of Blender mesh objects, vertex/polygon counts, shape-key names, armature objects, bone names, and unrelated scene objects.

## Run
Inventory only:

    blender --background approved-scene.blend --python tools/blender/inspect_alpha_scene.py

Inventory plus exact rig-profile name comparison:

    blender --background approved-scene.blend --python tools/blender/inspect_alpha_scene.py -- --rig-profile docs/3d/alpha-rig-profile.json

The profile path is optional. The JSON report distinguishes:
- `COMPATIBLE`: every declared blendshape and bone name exists exactly in the scene.
- `INCOMPATIBLE`: one or more declared blendshape or bone names are absent.
- `INCOMPLETE`: parameter controls were declared; this inspector does not infer their Blender implementation.

## Safety and limits
- Inspection is read-only; no scene data is created, renamed, linked, or deleted.
- No aliases, bone-axis conversions, or inferred mappings are accepted.
- A matching name does not prove that a shape key deforms the intended region or that a bone has correct orientation, weights, or motion.
- Parameter controls require a separately defined backend contract and remain unverified.
- Geometry quality, likeness, topology, deformation, materials, animation, and real-time rendering are not validated.
- A structurally compatible scene is not proof of ALPHA identity. Human review against immutable originals remains mandatory.

## Asset gate
The manifest lists five original JPGs, but their payloads are not present in this repository. No approved Blender scene, mesh, or armature asset is present. The comparison can therefore be tested with fixtures but cannot yet certify ALPHA's real model.
