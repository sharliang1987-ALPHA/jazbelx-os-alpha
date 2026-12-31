# ALPHA Agent — Blender reference workspace

## Purpose
This stage prepares a Blender scene from the five original reference photographs. It verifies each file against `REFERENCE-MANIFEST.json` using SHA-256 before loading it.

## Explicit non-goals
- It does not generate, sculpt, retouch, or infer a face.
- It does not claim to recover hidden facial geometry.
- It does not create a rig, textures, expressions, or a finished `.blend` asset.
- The original JPG files remain the source of truth and must remain byte-for-byte unchanged.

## Required layout
```
assets/alpha-agent-3d/references/
  REFERENCE-MANIFEST.json
  664333.jpg
  632869.jpg
  607320.jpg
  594243.jpg
  581883.jpg
tools/blender/
  build_alpha_reference_scene.py
```

## Run
From the repository root, with Blender installed:

```bash
blender --background --python tools/blender/build_alpha_reference_scene.py
```

The script exits with an error if a reference is missing or its byte count / SHA-256 differs from the manifest. In Blender it creates a dedicated collection named `ALPHA_REFERENCE_PHOTOS_IMMUTABLE` with one image-empty collection per reference. Only the first reference collection is visible initially; switch visibility to inspect each source independently.

## Acceptance gate for the next stage
Do not start facial sculpting until:
1. all five originals are present and hash-verified;
2. each view is oriented and labelled correctly by human inspection;
3. a modelling artist has documented which facial regions are visible in each view;
4. any unseen geometry is explicitly marked as an approximation pending Shar's approval.

## Current status
Reference workspace script: implemented.
Original image files in this repository: pending.
Blender scene execution: not yet verified in this environment.
Facial mesh / rig: not created.
