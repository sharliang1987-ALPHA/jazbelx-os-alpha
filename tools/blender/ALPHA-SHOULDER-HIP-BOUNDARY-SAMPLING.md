# ALPHA shoulder/hip boundary sampling — Block 20

## Purpose
Screen the provisional start rings of both upper arms and both thighs against the provisional torso/pelvis loft using normalized elliptical cross-section coordinates.

## Method
For each limb start-ring vertex, interpolate the torso loft's X/Y radii at the vertex Z coordinate. Compute normalized radial distance:
`rho = sqrt((x / rx(z))^2 + (y / ry(z))^2)`.
Values below 1 are inside the analytic torso cross-section, values above 1 are outside, and values close to 1 are near its boundary. Samples outside the torso loft's Z domain are counted and never extrapolated.

## Interpretation
This is a coarse screening metric for the provisional parametric definitions only. A mixed set of inside/outside samples is an intersection candidate, not proof of actual 3D mesh intersection. A near-surface result is not proof of a valid transition. The loft is an open, low-resolution scaffold and does not represent approved anatomy.

## Safety
The analyzer is pure Python and read-only. It creates no Blender objects, patches, welds, or edits. It does not use or alter canonical photos. Actual Blender evaluated mesh surface distance, loop correspondence, visual review, and deformation tests remain required.

All approval flags remain false.
