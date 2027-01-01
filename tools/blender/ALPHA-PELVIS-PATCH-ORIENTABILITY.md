# ALPHA pelvis patch orientability validation

Block 32 — combinatorial face-winding consistency.

Added `validate_alpha_patch_orientability.py`, a pure-Python checker that builds face adjacency through shared edges and propagates the required face-flip parity. It detects contradictory winding constraints and rejects edges used by more than two faces. It does not change face winding or mesh data.

The existing read-only pelvis bifurcation inspector now reports the orientability check and includes its result in the topology contract match. This verifies whether the current polygon complex admits a consistent orientation from its supplied face list. It is not a substitute for a full Blender BMesh manifold audit, nor does it validate anatomical fit or deformation.

Five tests cover an orientable quad strip, a locally reversed face, invalid repeated vertices, a non-manifold shared edge, and an open quad. Tests are authored; execution must be reported separately.

The current patch specification still requires three boundary loops (32/24/24), one connected component, genus zero, Euler characteristic -1, all quads, no non-manifold edges, and visual/deformation review. No pelvis-to-thigh patch geometry is generated or approved by this block.
