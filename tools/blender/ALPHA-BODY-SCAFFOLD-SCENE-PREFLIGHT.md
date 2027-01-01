# ALPHA body scaffold scene preflight

Block 29 — read-only Blender scene readiness check.

Checks that the pelvis and both thigh objects exist and are meshes. For each, reports world-space bounds and dimensions, object transforms, mesh counts, quad/non-quad face counts, boundary-loop sizes, modifiers, and loose/non-manifold edge indicators.

This is a scene preflight, not an anatomy assessment. It does not modify geometry or transforms. Boundary counts are descriptive; they do not prove the correct anatomical loop was selected. Run before the pelvis/thigh gap diagnostics.

Run:
`blender --background scene.blend --python tools/blender/preflight_alpha_body_scaffold_scene.py`

Pure helper tests:
`python -m pytest tools/blender/test_preflight_alpha_body_scaffold_scene.py`
