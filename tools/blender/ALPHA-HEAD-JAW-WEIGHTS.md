# Provisional head/jaw weighting

This builder creates normalized weights for only two controls: `CTRL_head` and `CTRL_jaw`. It adds an Armature modifier targeting `ALPHA_Facial_Rig_v0_1`. The jaw influence is a smooth vertical falloff on the existing blockout and is a technical starting point, not anatomy-calibrated skinning.

Eye and brow bones are intentionally not weighted: the current coarse ring mesh does not have approved eyelid or brow deformation topology. Do not treat their presence in the armature as working controls.

Run after the head and armature builders:
```bash
blender --background ALPHA_HEAD_BLOCKOUT_v0.1.blend --python tools/blender/build_alpha_facial_rig.py --python tools/blender/bind_alpha_head_weights.py
```

Pure weight functions can be tested without Blender:
```bash
cd tools/blender
python -m unittest -v test_bind_alpha_head_weights.py
```

The script refuses to overwrite existing target groups or duplicate an Armature modifier. It does not create shape keys, correctives, eye/brow weights, or verify deformation quality. Inspect the mesh in Blender and test jaw rotation before calling the binding production-ready.
