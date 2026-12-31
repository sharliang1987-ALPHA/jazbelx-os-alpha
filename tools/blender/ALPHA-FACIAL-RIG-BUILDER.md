# ALPHA facial control armature

## Run
Open the scene containing `ALPHA_Head_Blockout_v0_1` and run:
```bash
blender --background ALPHA_HEAD_BLOCKOUT_v0.1.blend --python tools/blender/build_alpha_facial_rig.py
```

The builder creates a six-bone armature with controls for head, jaw, left/right eyes, and left/right brows. It refuses to overwrite an armature with the same name.

## Explicit limitations
This is a structural armature only. It does not create vertex groups or skin weights, mesh deformation, constraints, drivers, shape keys, eyelid mechanics, visemes, animation clips, or a runtime controller. Bone placement is provisional and is not measured from ALPHA's photographs. The rig must be reviewed and bound to approved geometry before it can animate the face.
