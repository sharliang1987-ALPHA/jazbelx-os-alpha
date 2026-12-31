# ALPHA facial blockout builder

## Scope
This script creates a neutral editable head blockout from a small parametric ring profile. It is a starting volume for later sculpting and reference matching, not a likeness reconstruction, finished head, or facial rig.

## Run
From the repository root in an environment with Blender installed:
```bash
blender --background --python tools/blender/build_alpha_face_blockout.py
```
The script writes `ALPHA_HEAD_BLOCKOUT_v0.1.blend` to Blender's current project directory. It creates one head mesh and four provisional landmark guides. It does not load, edit, or overwrite any reference photograph.

## Limitations
- Profile dimensions are neutral blockout defaults, not measurements of ALPHA.
- Eye, nose, mouth, and chin markers are provisional guides only.
- No eyes, nose, lips, ears, hair, textures, shape keys, armature, or facial controls are generated.
- Identity likeness and deformation quality are not verified.
- Review and sculpt against canonical photographs before adding facial detail or rigging.

## Structural checks
The pure geometry helpers `validate_profile`, `make_vertices`, and `make_faces` can be imported and tested without Blender. Running `build_scene` requires Blender's `bpy` runtime.
