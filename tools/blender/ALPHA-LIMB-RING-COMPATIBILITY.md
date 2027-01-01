# ALPHA limb ring compatibility diagnostics — Block 18

## Purpose
Read-only analysis of the provisional elbow and knee ring pairs before any transition patch or weld is attempted.

## Measurements
- Angle between the two segment-axis directions, interpreted as the angle between ring-plane normals (using the absolute dot product).
- Best cyclic and reversed vertex correspondence between the two generated boundary rings.
- RMS and maximum per-vertex distance for that best correspondence.
- Whether the planes are within a 1-degree diagnostic threshold and whether corresponding coordinates match within 1e-8.

## Scope and limits
The analyzer imports the provisional limb segment parameters and computes the generated boundary rings. It does not inspect a Blender scene, modify objects, weld vertices, create transition patches, or prove anatomical correctness. The 1-degree and 1e-8 flags are diagnostic thresholds, not topology approval criteria. Shoulder-to-torso and hip-to-pelvis fits remain unevaluated.

## Required next validation
Run the analyzer in the same Python environment as the Blender builder, then inspect the actual generated mesh in Blender. A valid transition requires deliberate edge-loop correspondence and deformation review; matching center/radius parameters alone are insufficient.

All approval flags remain false: anatomy unverified, quad topology unapproved, rig not ready.
