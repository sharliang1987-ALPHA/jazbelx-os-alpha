# ALPHA Agent — Digital Human 3D Specification v0.1

**Project:** ALPHA OS / ALPHA Agent  
**Studio:** JAZBELX LABS®  
**Owner-facing identity:** Shar  
**Status:** Development specification — model not yet built  
**Branch:** `feat/alpha-digital-human-3d-v0.1`

## 1. Objective

Build a real-time, rigged 3D digital human for ALPHA Agent. This is not a 2D avatar, a static portrait, or a generated look-alike. The model must be based on the original reference photographs supplied by Shar and must be reviewed against those references before it can be accepted as Alpha.

The intended runtime capabilities are:
- natural head and eye movement;
- blinking and gaze direction;
- speech with phoneme-driven lip synchronization;
- smile, laughter, surprise, curiosity, concentration, and neutral expressions;
- later, upper-body gestures and full-body animation.

## 2. Immutable visual identity

The five photographs attached in the current project conversation are the working reference set for this modelling task.

Rules:
- Never regenerate, redraw, retouch, beautify, stylize, face-swap, or replace the source photographs.
- Never use an AI-generated portrait as a substitute for the reference subject.
- Keep every source photograph unchanged and separate.
- Use the photographs as modelling and texture references only; the final 3D mesh is a new geometric asset, not a modified photograph.
- Do not claim hidden facial geometry is recovered from views that do not show it. Unseen regions must be modelled conservatively and remain subject to Shar's approval.
- The final facial likeness must be checked in neutral pose and in multiple expressions. A model is not accepted merely because it resembles the hairstyle or overall aesthetic.

## 3. Reference handling and repository assets

The five reference images are available in the current conversation, but they have **not yet been committed as binary files** to this repository.

Before asset registration:
1. Preserve the original bytes of each supplied image.
2. Record the actual original filename, byte size, dimensions, and SHA-256 digest.
3. Store each photograph as a separate file under `assets/alpha-agent-3d/references/`.
4. Do not invent filenames or checksums; record them only after the actual files are committed.
5. Keep source references read-only in the modelling workflow.

## 4. Proposed asset layout

```text
assets/alpha-agent-3d/
  references/             # untouched original photographs; pending binary registration
  model/
    alpha_agent.blend     # editable Blender source; not yet created
    exports/
      alpha_agent.glb     # runtime export; not yet created
      alpha_agent.fbx     # interchange export; optional
  textures/               # authored model textures, separate from source photographs
  documentation/
    MODEL-VALIDATION.md
```

## 5. Production pipeline

### Stage A — reference preparation
- Inventory the five original photographs.
- Identify camera angle, visible facial landmarks, lighting differences, occlusions, and hairstyle silhouette.
- Select the clearest front/three-quarter views for proportion checks.
- Do not alter source pixels.

### Stage B — facial blockout and likeness review
- Create a neutral head blockout in Blender.
- Match visible proportions: skull silhouette, jaw, cheeks, brow, eye spacing, nose, lips, chin, ears, freckles/moles placement, and hairline.
- Review front, three-quarter, and profile renders beside the original references.
- Obtain Shar's approval before detailed sculpting.

### Stage C — detailed head and hair
- Sculpt facial planes and details without changing the reference identity.
- Build the short, layered black hairstyle and side-swept fringe as actual 3D geometry or groomed hair.
- Create physically plausible skin and hair materials. Do not paint over or edit the source photographs.

### Stage D — facial rig
- Build a facial control rig with blink, eye aim, brows, jaw, lips, cheeks, smile, and phoneme shapes.
- Include expression targets for neutral, smile, laughter, surprise, curiosity, concern, and concentration.
- Prevent facial deformation from changing the underlying likeness.

### Stage E — body and wardrobe
- Build neck and body proportions after the head is approved.
- Develop the black / graphite / silver ALPHA suit with restrained violet accents as separate 3D assets.
- Clothing and lighting may change; the approved facial identity and hairstyle may not.

### Stage F — animation and runtime
- Add body rig, eye/head tracking, idle motion, gesture library, and speech animation.
- Drive lip sync from phoneme/viseme events emitted by the voice runtime.
- Expose a stable runtime interface for expression, gaze, and animation state.
- Integrate only after standalone tests pass.

## 6. Tooling direction

- **Blender:** primary modelling, sculpting, retopology, UVs, rigging, and source project.
- **GLB/glTF:** preferred first runtime interchange format.
- **FBX:** optional interchange export where needed.
- **Runtime renderer:** choose after measuring target hardware and desktop integration constraints. Do not make Unreal Engine a mandatory dependency for the lightweight ALPHA OS desktop.
- **Facial rig:** use a documented blendshape/viseme naming contract so the voice system is independent of the modelling application.

## 7. Performance constraints

ALPHA OS must retain a lightweight desktop path. The digital human must be an optional, capability-detected visual service:
- never block login or desktop startup;
- degrade gracefully when GPU acceleration is unavailable;
- offer a low-quality/low-frame-rate mode where feasible;
- keep voice and agent control usable if 3D rendering is disabled;
- never claim live GPU, temperature, or performance data unless read from the actual device.

## 8. Acceptance criteria

The 3D model is not accepted until all are true:
1. Shar approves the neutral face against the original photographs.
2. The black short layered hairstyle and side-swept fringe are recognizably faithful.
3. Front and three-quarter views preserve the reference facial proportions.
4. Smile, laughter, surprise, blink, and speech shapes deform naturally without identity drift.
5. The source Blender project and exported GLB are present and open successfully.
6. The model runs in a standalone viewer with documented hardware requirements.
7. Voice-driven viseme playback and expression switching pass repeatable tests.
8. The original photographs remain unchanged and are stored separately from generated model textures.

## 9. Current verified status

| Item | Status |
|---|---|
| Five reference photographs supplied in conversation | Available as conversation attachments |
| Original photo binaries committed to GitHub | Not done |
| 3D head mesh | Not created |
| Hair geometry/groom | Not created |
| Body mesh and wardrobe | Not created |
| Facial/body rig | Not created |
| Blender source project | Not created |
| GLB/FBX export | Not created |
| Voice/lip-sync integration | Not implemented |
| Technical specification | This document |

**Do not report the 3D character as built, animated, or integrated until the corresponding files and tests exist.**
