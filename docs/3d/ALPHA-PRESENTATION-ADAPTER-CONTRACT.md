# ALPHA Presentation Adapter Contract

Status: implemented renderer-neutral adapter with deterministic unit tests.
This is not a renderer or a completed digital-human integration.

## Responsibility

The presentation adapter is the narrow boundary between validated ALPHA
expression plans and a future renderer. It accepts only an active plan held by
`AlphaExpressionRuntime`, checks expiry and identity again, and emits an
immutable `PresentationCommand`.

The command contains only:
- plan and dialogue-turn identifiers;
- one bounded mode, emotion, gaze, and gesture symbol;
- monotonic expiry;
- an optional audio-session identifier;
- a bounded immutable tuple of viseme events.

No arbitrary bone transforms, file paths, URLs, shell commands, scripts,
shader source, or renderer-specific executable payloads are accepted.

## Failure behavior

- A cancelled or expired plan is not submitted.
- The adapter revalidates nested speech data because accepted plan payloads may
  still contain mutable nested objects.
- A malformed active plan, renderer rejection, or renderer exception moves the
  expression runtime to `degraded` when that transition is legal and requests
  neutralization from the renderer.
- Manual neutralization does not change dialogue/runtime state.
- The adapter does not grant device permissions or bypass Guardian.

## Renderer port

A future renderer implementation must provide only:
- `submit(PresentationCommand) -> bool`
- `neutralize(reason) -> None`

Renderer-specific controls, blendshape names, and animation clips belong behind
that port. They must be mapped from the bounded symbolic command using an
approved rig profile. The renderer must not receive direct OS, network, or
permission-management capabilities.

## Verified tests

The unit suite covers:
- bounded symbolic command creation;
- immutable viseme conversion;
- expiry and cancellation rejection;
- renderer rejection and exception fail-closed behavior;
- mutation of nested accepted payloads;
- manual neutralization without dialogue-state mutation.

## Explicit limitations

- No Blender mesh, facial rig, blendshape set, GLB, or FBX is present yet.
- No real renderer implements the port.
- No live audio playback or viseme scheduling is connected.
- No GPU capability detection or performance measurement is performed here.
- A passing adapter test does not establish facial likeness or model approval.
