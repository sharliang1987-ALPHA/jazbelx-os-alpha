# ALPHA three-boundary quad patch count contract

Block 33 — combinatorial feasibility arithmetic.

The planned pelvis-to-thigh patch has three boundary loops with 32, 24, and 24 edges, so the total boundary edge count is B=80. For a connected orientable genus-zero surface with three boundary components, Euler characteristic is:

`V - E + F = 2 - 2g - b = -1`

For an all-quad manifold surface, counting face-edge incidences gives:

`4F = 2E - B`

Combining these identities yields:

- `F = I + B/2 + 1`
- `V = B + I`
- `E = 2F + B/2`

where I is the number of interior vertices. At the purely arithmetic lower bound I=0, the counts are V=80, E=122, F=41. This is a necessary count identity, not a construction recipe or proof that a valid all-quad pair-of-pants mesh exists with the desired flow.

Added `validate_alpha_quad_patch_counts.py` and five tests. The validator rejects count sets that violate the expected Euler characteristic or quad incidence identity. It does not check connectivity, boundary-cycle structure, orientability, non-manifold edges, geometry, or anatomy. Those remain separate gates.

No geometry is generated or approved in this block.
