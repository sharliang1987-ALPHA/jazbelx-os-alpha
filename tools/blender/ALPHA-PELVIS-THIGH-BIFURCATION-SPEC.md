# ALPHA pelvis-to-thigh bifurcation topology specification v0.1

## Stage
Topology layout specification only. No mesh, patch, weld, or anatomical surface
was generated in this block.

## Boundary contract
The intended patch is one connected surface with three distinct open boundary
loops: one 32-segment lower-pelvis boundary, one 24-segment left thigh root,
and one 24-segment right thigh root. The loops must not be capped or directly
welded to one another. This preserves the existing pelvis/thigh transition
contract and avoids a direct 32-to-24 loop weld.

## Surface flow regions
The patch must explicitly route lower abdominal center flow into left/right
inguinal fans, preserve a central groin bridge, continue into separate inner
thigh transitions, and connect left/right gluteal and outer-hip flow regions.

## Topological target
For a connected, orientable, genus-zero surface with three boundary loops,
the expected Euler characteristic is -1. This is a mathematical target for a
future actual mesh inspection, not evidence that a mesh currently satisfies it.
The final patch is intended to contain quads only, without triangles, n-gons,
non-manifold edges, or pole vertices at the groin fold.

## Build and validation sequence
1. Preserve and identify all three source boundary loops.
2. Establish the lower abdominal centerline and the central groin bridge.
3. Route left/right inguinal and inner-thigh flow separately.
4. Route left/right gluteal and outer-hip flow.
5. Resolve valence and quad flow away from the groin fold.
6. Inspect actual boundary correspondence, connectedness, orientability,
   Euler characteristic, manifoldness, and face valence in Blender.
7. Review the front, side, rear, and three-quarter references.
8. Run the specified hip and pelvis deformation suite.

All acceptance gates remain false until actual geometry is generated and
inspected. Boundary counts or a passing JSON validator do not prove anatomical
fit, surface contact, or deformation quality.
