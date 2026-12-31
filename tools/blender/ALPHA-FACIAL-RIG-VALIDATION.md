# ALPHA facial rig validator

The validator is read-only and reports whether the scene satisfies the minimum facial rig contract. It checks the head mesh, armature object, six named bones, the 16 proposed shape keys, an Armature modifier targeting the rig, and matching vertex groups.

Run in Blender:
```bash
blender --background ALPHA_HEAD_BLOCKOUT_v0.1.blend --python tools/blender/validate_alpha_facial_rig.py
```

The pure function `validate_contract` can be tested without Blender:
```bash
cd tools/blender
python -m unittest -v test_validate_alpha_facial_rig.py
```

A PASS means only that the structural contract exists. It does not establish good weights, usable deformation, facial likeness, expression quality, or animation readiness. The validator does not modify scene data or reference photographs.
