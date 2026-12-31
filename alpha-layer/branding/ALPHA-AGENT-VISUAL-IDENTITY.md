# ALPHA Agent — Official Visual Identity

**Status:** Canonical visual direction  
**Product:** ALPHA OS / ALPHA Agent  
**Studio:** JAZBELX LABS®  
**User-facing greeting:** “Bienvenido, Shar”

## Canonical character reference

The official ALPHA Agent character is based on the two visual references supplied by Shar on 2026-12-31.

Preserve the same recognizable character across future illustrations and interface artwork:
- Feminine-presenting AI avatar.
- Short, dark/black hair with a natural side-swept fringe.
- Warm skin tone with visible freckles.
- Direct, calm, confident expression.
- Small facial jewelry and subtle gold hoop earring as seen in the reference.
- Futuristic black technical suit with metallic details and the luminous ALPHA “A” emblem.
- Do not replace her with a generic assistant avatar or substantially change her face, hairstyle, or identity between assets.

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

- The character artwork and dashboard are visual design references; never display fabricated telemetry as live device data.
- Every metric must be supplied by a real system monitor/service and show an unavailable state when unsupported.
- Keep the desktop shell lightweight and responsive on low-resource hardware.
- Voice activation, microphone access, camera access, and privileged actions must be governed by explicit permissions and Guardian policy.
- Preserve the character identity in future image generation and UI assets.

## Asset organization

Store approved source artwork in this directory using stable descriptive filenames, for example:
- `alpha-agent-official-reference.png` — approved character reference.
- `alpha-agent-dashboard-purple.png` — approved main dashboard concept.

This document is the canonical text specification for future ALPHA Agent visual work. The PNG source artwork still needs to be added as binary repository assets; do not treat this Markdown file as the image itself.
