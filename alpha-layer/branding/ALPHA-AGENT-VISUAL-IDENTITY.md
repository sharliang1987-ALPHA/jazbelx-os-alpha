# ALPHA Agent — Official Visual Identity

**Status:** Strict canonical visual-asset policy  
**Product:** ALPHA OS / ALPHA Agent  
**Studio:** JAZBELX LABS®  
**User-facing greeting:** “Bienvenido, Shar”

## Non-negotiable rule: the two original photographs are Alpha

The two original photographs supplied by Shar on 2026-12-31 are the ONLY official visual representations of ALPHA Agent.

They are not prompts, inspiration, style references, or material to be reconstructed. They are the canonical assets themselves.

**Strictly prohibited:**
- Reconstructing, regenerating, redrawing, retouching, enhancing, face-swapping, stylizing, or otherwise altering either photograph.
- Creating a new face, a similar face, an approximation, a synthetic portrait, or a substitute character.
- Using image generation to create another version of Alpha, even if it appears similar.
- Changing facial features, hair, skin, freckles, expression, proportions, clothing, or any other visible part of the original photographs.
- Treating generated dashboard artwork or derivative illustrations as official Alpha character imagery.

**Required handling:**
- Whenever Alpha's visual presence is needed, use one of the two original photographs exactly as supplied, without alteration.
- Preserve the original image pixels. Do not crop, recolor, filter, composite, inpaint, upscale with generative methods, or apply visual effects to the photograph.
- Interface elements may be placed in separate surrounding UI regions, but must not cover, distort, modify, or become composited into the original photograph. Display the photo as an unchanged image asset.
- If the original image files are not available to a workflow, do not generate a replacement. Leave the asset slot empty or show a neutral placeholder until the original file is supplied.
- Keep the two original photographs as separate source assets. Do not merge them into a new composite.

## Main interface palette

The preferred ALPHA Agent workspace palette is:
- **Primary:** deep violet / purple.
- **Base:** near-black and charcoal.
- **Metallic:** silver, graphite, and cool steel highlights.
- **Accent:** restrained electric violet glow; cyan may be used sparingly for system telemetry or status distinction.
- Avoid making bright cyan the dominant color of the main workspace.

## Main dashboard direction

ALPHA Agent is the first screen shown after the user enters ALPHA OS. It is the system's main command center, not merely a chat window.

The dashboard should prioritize:
1. One of the two untouched original Alpha photographs, displayed as-is.
2. Live device telemetry: CPU, memory, storage, temperature, GPU where available, network.
3. Process and service activity with resource consumption.
4. Guardian security state, permissions, access events, and alerts.
5. Shortcuts to the user's principal work tools and projects.
6. Current tasks, recent activity, and project status.
7. Personalized greeting: **“Bienvenido, Shar”**.

## Interaction and implementation principles

- Character photographs are immutable source assets, not editable design material.
- Never display fabricated telemetry as live device data.
- Every metric must be supplied by a real system monitor/service and show an unavailable state when unsupported.
- Keep the desktop shell lightweight and responsive on low-resource hardware.
- Voice activation, microphone access, camera access, and privileged actions must be governed by explicit permissions and Guardian policy.

## Asset organization

The two original photographs must eventually be stored as two separate, byte-preserving binary files in this directory. Do not invent filenames as proof of upload; record the actual filenames only after the original files are committed.

This Markdown file records the binding policy. It is not a substitute for the two original photographs. Until both originals are present in the repository, the visual-asset registration remains incomplete.
