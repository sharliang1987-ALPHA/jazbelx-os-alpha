# ALPHA Blender scene inspection v0.1

## Purpose
The inspector performs a read-only structural inventory of the currently opened Blender scene. It reports mesh objects, vertex/polygon counts, shape-key names, armature objects, bone names, and unrelated scene objects.

## Run
    blender --background path/to/approved-alpha-scene.blend --python tools/blender/inspect_alpha_scene.py

The report is emitted as JSON. Exit code 0 means a mesh and a non-empty armature were found and at least one mesh exposes shape keys. Exit code 1 means the scene is structurally incomplete. Exit code 2 means the script was not run inside Blender.

## Safety and limits
- The inspector does not modify the scene or its objects.
- It does not rename controls, create geometry, generate a face, or change source photographs.
- It does not infer that shape keys correspond to ALPHA's rig profile. A later explicit compatibility check must compare exact profile control names and kinds against the actual scene.
- It does not validate likeness, topology quality, weights, deformation, materials, eye direction, animation, or real-time rendering.
- A structurally present scene is not an approved ALPHA digital human. Human review against the immutable original photographs remains mandatory.

## Current asset gate
The repository manifest names five original photographs, but the JPG payloads are not currently present in the repository. No approved Blender scene, mesh, or armature asset is present either. Therefore this inspector can be tested against controlled fixtures, but it cannot yet report on ALPHA's real model.
