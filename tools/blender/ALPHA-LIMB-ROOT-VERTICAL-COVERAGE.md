# ALPHA limb-root vertical coverage — Block 21

## Purpose
Measure the vertical extent of each provisional upper-arm and thigh start ring and compare it with the vertical domain of the provisional torso/pelvis loft.

## Why this block exists
The current torso loft spans Z 2.95–5.18. The limb roots are independently generated rings, and their planes are perpendicular to each limb segment's centerline. Therefore, a root ring can extend above or below its center Z. This preflight measures the actual generated ring samples rather than assuming the center Z is the full extent.

## Output
For each shoulder and hip root, the report includes ring minimum/maximum Z, torso domain minimum/maximum Z, any vertical gap, and a screening domain with configurable margin. The recommended domain is a mathematical coverage target only.

## Explicit limitations
Vertical coverage does not establish surface intersection, correct anatomical silhouette, a valid shoulder/axilla or pelvis/groin transition, or quad-loop correspondence. The report must not be used to automatically extend the pelvis or weld limb tubes. Anatomical proportions still require review against the canonical source references and visual inspection in Blender.

## Safety
Read-only Python calculations. No Blender scene changes, mesh creation, welding, source-photo edits, or approval state changes. All anatomical and rigging approval flags remain false.
