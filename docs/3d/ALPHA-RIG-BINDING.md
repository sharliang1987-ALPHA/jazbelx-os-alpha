# ALPHA Rig Binding Layer

Status: implemented pure-Python mapping with unit tests; no renderer or model
asset is connected.

## Responsibility

`AlphaRigBinding` accepts the immutable `PresentationCommand` produced by
the presentation adapter and a rig profile that passes
`validate_rig_profile`. It converts symbolic emotion and viseme names into
time-indexed `RigFrame` values.

Each frame contains:
- the validated rig identifier;
- a non-negative offset in the audio-session timeline;
- the symbolic gaze and gesture intents, preserved unchanged;
- a sorted immutable tuple of blendshape name/value pairs.

## Composition

- The selected expression is applied as the base face state.
- Each viseme event overlays its mapped blendshapes on that expression.
- A shared control is emitted once, using the maximum declared positive
  activation value.
- Speaking plans produce one frame per viseme event in timestamp order.
- A speaking plan with no visemes still produces an expression frame.
- Non-speaking plans cannot carry an audio session or viseme sequence.

Only blendshape control values are emitted by this layer. Gaze and gesture
labels are preserved as symbolic intents but are not converted into eye, head,
arm, or hand transforms. Bone transforms, eye aim, head pose, and gesture
animation remain separate future channels and cannot be inferred from a viseme
mapping.

## Safety and limitations

The binder rejects unknown emotions/visemes, missing audio session IDs,
mutable viseme sequences, and non-monotonic event times. It never loads files,
executes scripts, or communicates with Blender or a renderer.

The values are deterministic profile-range activations, not calibrated facial
motion. Natural deformation, expression blending, anatomical limits, timing
quality, and likeness preservation require a real rig and visual review.
