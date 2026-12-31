# ALPHA fused body surface preview v0.1

## Purpose
Fuse the separate body volume meshes into one continuous surface preview using Blender's voxel remesh. This is an intermediate surface-union stage only.

## Safety and non-destructive behavior
- Reads mesh objects from `ALPHA_BODY_BLOCKOUT`.
- Duplicates source meshes into `ALPHA_BODY_SURFACE_PREVIEW`.
- Joins and remeshes only the duplicates.
- Does not modify the source body-volume collection, facial blockout, reference images, or head assets.
- Re-running replaces only the generated preview object.

## Run
After the body volume builder:
```bash
blender --background --python tools/blender/build_alpha_body_surface_preview.py
```

## Limitations
Voxel remesh creates a fused surface but does not guarantee clean quad flow. The result may soften or erase anatomical transitions and small forms. It is not approved for skinning, animation, or final export. It must be inspected in Blender and retopologized into deliberate quad loops around shoulders, elbows, wrists, hips, knees, ankles, hands, and feet before rigging.

## Pure settings tests
```bash
python -m unittest discover -s tools/blender -p 'test_alpha_body_surface_preview.py'
```
Blender execution and mesh quality remain unverified until run and visually inspected.
