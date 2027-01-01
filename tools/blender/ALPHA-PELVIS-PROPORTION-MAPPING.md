# ALPHA pelvis proportion mapping v0.1

## Purpose
Bind the verified normalized controls from `Alpha.ara-character.json` to the
pelvis, gluteal, and upper-leg modeling requirements without pretending that
normalized controls are physical measurements.

## Source controls
- `muscle`: 0.70
- `weight`: 0.40
- `height`: 0.50
- `proportions`: 0.70
- `modifiers.hip/hip-scale-depth`: 0.50
- `modifiers.buttocks/buttocks-volume`: 0.58
- `modifiers.armslegs/upperleg-fat`: 0.32
- `modifiers.armslegs/upperleg-muscle`: 0.44
- `modifiers.armslegs/lowerleg-fat`: 0.32
- `modifiers.armslegs/lowerleg-muscle`: 0.41

These are normalized controls. They are not centimeters, circumferences, or
direct world-space radii. The mapping deliberately does not convert them
linearly into mesh coordinates.

## Existing scaffold baseline
The current pelvis guide center/radii and thigh-root coordinates remain
provisional. They have not been calibrated against the front, side, rear, and
three-quarter body references.

## Next calibration sequence
1. Review pelvis width and waist transition in the front reference.
2. Review pelvis depth and gluteal projection in the side reference.
3. Review gluteal volume and symmetry in the rear reference.
4. Review inguinal and gluteal flow in the three-quarter reference.
5. Reconcile the thigh-root spacing and orientation.
6. Only after those reviews, prepare the dedicated bifurcation patch topology.

## Safety and acceptance
The existing pelvis-to-thigh contract prohibits automatic geometry generation
at this stage. This block therefore adds source mapping and validation only;
it does not create or weld a pelvis mesh. All anatomical, topology, and rig
acceptance gates remain false.
