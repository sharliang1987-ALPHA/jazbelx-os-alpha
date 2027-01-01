# ALPHA body scaffold scene builder

Block 30 — deterministic scene assembly entry point.

The script calls the existing torso/pelvis scaffold builder and the existing limb scaffold builder in sequence. It avoids duplicating their geometry definitions and produces the named objects expected by the scene preflight and pelvis/thigh boundary diagnostics.

Run from the repository root:
`blender --background --python tools/blender/build_alpha_body_scaffold_scene.py`

Then run:
`blender --background --python tools/blender/preflight_alpha_body_scaffold_scene.py`

The builder recreates the provisional torso and limb objects with their existing builders' behavior. It does not join objects, create anatomical transitions, modify source photographs, or approve anatomy/topology/rigging. No Blender execution is claimed by adding this script.
