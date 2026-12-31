# ALPHA Digital Human — Facial Modeling Specification v0.1

## Status
**Specification only.** No facial mesh, texture, armature, shape keys, Blender source, or GLB is created by this document.
Target branch: feat/alpha-digital-human-3d-v0.1

## Identity and source policy
- The two photographs designated by Shar as ALPHA's official facial references are the canonical identity sources.
- Five additional photographs documented in the existing reference archive are complementary views of the same identity. They are supporting references, not alternative identities.
- Preserve every source image byte-for-byte. Never retouch, regenerate, stylize, replace, or overwrite a source photograph.
- Use the canonical pair to establish facial identity and front-facing proportions. Use complementary views only to resolve visible side/profile, hair silhouette, ear, and depth cues.
- Do not infer hidden geometry as fact. Mark occluded or unobserved regions as provisional geometry and request approval before treating them as final.
- The existing five-image manifest must be reconciled with the two official photographs and the newly supplied files before the reference-scene builder is run. Do not silently replace the current manifest or its archive.

## Visual observations to preserve
Based on the two supplied official reference images:
- Short, dense, dark hair with a side-swept fringe; hair is a separate asset from the facial skin mesh.
- Soft oval facial outline with gently rounded cheek volume.
- Dark eyes with a natural almond-like opening and defined upper eyelids.
- Dark, shaped eyebrows.
- A narrow-to-medium nasal bridge with a softly rounded tip; exact depth and profile remain provisional until side references are registered.
- Full lips with a defined Cupid's bow; preserve asymmetry visible in the photographs rather than forcing bilateral perfection.
- Visible freckles across the nose and cheek region; freckles belong in a non-destructive material/texture layer, not as geometry.
- Preserve natural skin detail and avoid smoothing away identifying features.
These are qualitative observations, not measured anthropometric dimensions. Do not invent numeric proportions from the photographs.

## Modeling order
1. Register and label source images; verify hashes and image orientation.
2. Establish a neutral head blockout: cranium, jaw, chin, cheek volume, and neck transition.
3. Match front-view landmarks against the canonical photographs: eye centers, inner/outer canthi, brow line, nose base, mouth corners, lip line, chin point, and facial contour.
4. Add depth using the complementary profile/three-quarter views. Where no reliable profile exists, leave depth parameters explicitly provisional.
5. Build clean, predominantly quad facial topology with deformation loops around eyes, mouth, nasolabial region, and jaw.
6. Create separate eye, teeth, tongue, and hair assets; do not merge hair into facial skin.
7. Add facial shape keys and an armature only after the neutral mesh has passed reference review.
8. Validate neutral, blink, jaw-open, smile, brow, and gaze deformations before export.

## Facial rig naming proposal
Use stable, explicit names compatible with the existing scene inspector's exact-name comparison.
### Shape keys
- face_blink_L, face_blink_R
- face_eye_squint_L, face_eye_squint_R
- face_brow_raise_L, face_brow_raise_R
- face_brow_furrow
- face_jaw_open
- face_lip_smile_L, face_lip_smile_R
- face_lip_frown_L, face_lip_frown_R
- face_lip_pucker
- face_lip_funnel
- face_cheek_raise_L, face_cheek_raise_R
### Bones / controls
- CTRL_head
- CTRL_jaw
- CTRL_eye_L, CTRL_eye_R
- CTRL_brow_L, CTRL_brow_R
The list is a proposed minimum contract, not a claim that these controls exist. Additional phoneme/viseme controls should be added only when the speech/lip-sync pipeline requires them.

## Acceptance gates
### Reference integrity
- Canonical pair and complementary views are explicitly identified in the manifest.
- SHA-256 and byte size are recorded for every source.
- Original files remain unchanged.
- The five existing references are confirmed as complementary views of the same ALPHA identity.
### Geometry
- Front-view landmarks and silhouette reviewed against the canonical pair.
- Side/depth dimensions reviewed against a valid profile reference or marked provisional.
- No obvious holes, non-manifold boundaries, flipped normals, or disconnected facial skin islands.
- Facial topology supports eyelid, mouth, and jaw deformation.
### Rig
- All declared shape keys and bones exist with exact names.
- Blink, gaze, jaw-open, smile, and brow tests pass without severe mesh collapse.
- Inspector report records structural presence; it must not claim likeness or deformation quality without separate review.
### Export
- Save editable Blender source.
- Export GLB with mesh, armature, materials, and supported facial morph targets.
- Re-import the GLB in a clean scene and verify hierarchy, materials, and morph-target names.

## Current verified limitations
- The repository currently contains a five-image reference manifest and a Blender reference-scene builder.
- The builder only verifies and places reference images; it explicitly does not create facial geometry or a rig.
- The scene inspector can report meshes, armatures, bones, and shape keys, but does not verify identity likeness or deformation quality.
- No facial mesh, facial rig, finished Blender scene, or exported GLB has been verified yet.