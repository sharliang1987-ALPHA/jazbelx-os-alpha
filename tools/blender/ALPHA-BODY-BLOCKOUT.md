# ALPHA body volume blockout v0.1

## Input
Derived from Shar's `Alpha.ara-character.json` (ara-character v1). The source file is not modified. Normalized character parameters are recorded in the script as a reproducible profile.

## Generated scope
Body only: pelvis, lower/upper torso, shoulder mass, neck, upper arms, elbows, forearms, hands, thighs, knees, calves, and feet. No head, face, hair, clothing, materials, or accessories are generated. The front direction is negative Y. The body is arranged in a neutral A-pose.

## Important interpretation
The source parameters are normalized generator controls, not anthropometric measurements. The builder maps them to provisional volume dimensions. It does not claim to reproduce exact anatomy or likeness. The body parts are separate ellipsoid meshes in one collection; this is a volume/blockout stage, not continuous anatomical topology, a deformation-ready skin, or a finished character.

## Run
```bash
blender --background --python tools/blender/build_alpha_body_blockout.py
```

The script creates or rebuilds only the `ALPHA_BODY_BLOCKOUT` collection. It does not modify the existing head blockout, facial assets, reference photos, or other collections.

## Verification
Pure profile validation and dimension derivation can be tested without Blender:
```bash
python -m unittest discover -s tools/blender -p 'test_alpha_body_profile.py'
```
Blender scene execution, visual proportions, topology quality, and rig deformation remain unverified until the script is run in Blender and reviewed.
