# ALPHA facial feature-volume blockout

## Run
First run the neutral head builder, then execute:
```bash
blender --background ALPHA_HEAD_BLOCKOUT_v0.1.blend --python tools/blender/add_alpha_face_feature_blockout.py
```

The script creates separate editable ellipsoid guide meshes for eye socket volumes, nose bridge/tip/wings, upper/lower lip volumes, and ears. It does not sculpt the head mesh, create eyelids or a mouth opening, generate hair, add textures, or create a facial rig.

## Coordinate and identity limitations
- Negative Y is the front direction in the current blockout coordinate system.
- All feature coordinates and dimensions are provisional scaffold values, not measurements extracted from ALPHA's photographs.
- The volumes are intentionally separate so they can be moved, reshaped, or replaced during manual sculpting and reference alignment.
- No likeness or anatomy-quality claim is made. Review the result in Blender against the canonical photographs before proceeding.
- Reference photographs are not loaded or modified by this script.
