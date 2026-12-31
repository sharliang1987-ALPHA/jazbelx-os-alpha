# ALPHA Agent — Official Visual Identity

**Status:** Canonical visual direction  
**Product:** ALPHA OS / ALPHA Agent  
**Studio:** JAZBELX LABS®  
**User-facing greeting:** “Bienvenido, Shar”

## Canonical face and hair — highest-priority identity lock

The two reference images supplied by Shar on 2026-12-31 are the primary and authoritative references for Alpha's face and hair. These features take priority over clothing, pose, lighting, interface styling, and background.

When creating or selecting any future Alpha artwork:
- Preserve the same recognizable face from the references; do not substitute a generic or newly invented face.
- Preserve the short, very dark/black hair, its layered shape, side-swept fringe, and the way the fringe falls diagonally across the forehead and frames one side of the face.
- Preserve the visible freckles across the cheeks and nose, warm natural skin tone, eye shape and gaze, nose, lips, and overall facial proportions.
- Preserve the calm, confident, direct expression and the subtle facial details visible in the references, including the small gold hoop earring.
- Keep facial identity and hairstyle consistent across front-facing, three-quarter, full-body, seated, and action poses. Do not lengthen the hair, change its color, remove the fringe, smooth away the freckles, or materially alter facial proportions.
- If a new render cannot maintain the reference face reliably, prefer using the original reference image rather than inventing a different face.

## Character styling

- Feminine-presenting AI avatar.
- Futuristic black technical suit with metallic silver details.
- Luminous ALPHA triangular “A” emblem.
- The suit, accessories, pose, and environment may vary by scene, but must not override the face-and-hair identity lock above.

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
1. A prominent Alpha visual presence and voice interaction.
2. Live device telemetry: CPU, memory, storage, temperature, GPU where available, network.
3. Process and service activity with resource consumption.
4. Guardian security state, permissions, access events, and alerts.
5. Shortcuts to the user's principal work tools and projects.
6. Current tasks, recent activity, and project status.

Use the personalized greeting **“Bienvenido, Shar”**. Do not use the legal name in the greeting or prominent UI.

## Interaction and implementation principles

- Character artwork and dashboard concepts are visual design references; never display fabricated telemetry as live device data.
- Every metric must be supplied by a real system monitor/service and show an unavailable state when unsupported.
- Keep the desktop shell lightweight and responsive on low-resource hardware.
- Voice activation, microphone access, camera access, and privileged actions must be governed by explicit permissions and Guardian policy.
- Preserve the canonical face and hairstyle in all future image generation and UI assets.

## Asset organization

Store approved source artwork in this directory using stable descriptive filenames, for example:
- `alpha-agent-official-reference.png` — approved character reference image(s).
- `alpha-agent-dashboard-purple.png` — approved main dashboard concept.

This Markdown file is the canonical identity specification. The original supplied reference images and generated artwork still need to be committed as binary repository assets; do not treat this document as the image files themselves.
