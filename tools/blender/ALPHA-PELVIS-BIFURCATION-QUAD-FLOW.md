# ALPHA pelvis bifurcation quad-flow layout v0.1

This block defines a graph-level routing plan only. It does not generate vertices, faces, coordinates, or a Blender mesh.

## Boundary contract
The patch retains three independent boundaries: 32 segments at the lower pelvis and 24 segments at each thigh root. They remain distinct and uncapped.

## Flow routing
The lower abdominal center branches into left and right inguinal paths that pass around a central groin bridge and continue into separate inner-thigh roots. Rear flow branches from the pelvis boundary through left/right gluteal and outer-hip regions to the corresponding thigh roots. Four required paths are encoded in the JSON so the left/right front and rear routes can be checked independently.

## Quad strategy
Keep left/right branch structure explicit. Avoid poles in the groin fold. Move unavoidable valence transitions toward lower-curvature zones, subject to later visual and deformation review. This is a routing principle, not a guarantee that a valid all-quad patch has already been solved.

## Calibration and approval
Front, side, rear, and three-quarter references are required before coordinates are assigned. All geometry, manifold, deformation, and approval gates remain false. A passing graph validator only checks the abstract routing contract.
