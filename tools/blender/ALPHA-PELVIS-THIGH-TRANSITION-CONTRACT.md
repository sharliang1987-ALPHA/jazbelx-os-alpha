# ALPHA pelvis-to-thigh transition contract — Block 22

## Decision
Do not repair the lower pelvis by simply extending the existing elliptical torso loft. The existing structure has one continuous lower torso boundary with 32 segments and two independent thigh root boundaries with 24 segments each. These are not matching loops and do not define a valid bifurcation.

## Required topology
The final surface must transition from one pelvis shell into two distinct thigh roots through a dedicated bifurcation patch. The central groin bridge, left/right inguinal transitions, and left/right gluteal transitions must be modeled explicitly. Thigh root loops remain distinct. A direct 32-to-24 weld is prohibited.

## Evidence still required
- Align proportions against the canonical source references without altering them.
- Inspect actual evaluated Blender surfaces and intersections.
- Establish boundary-loop correspondence and edge flow.
- Review groin and gluteal folds visually.
- Run bilateral hip flexion, extension, abduction, adduction, and pelvis tilt deformation tests.
- Validate manifoldness and quad topology before rigging.

## Scope and safety
This is a design contract and validator only. It does not extend the torso, generate a pelvis mesh, create transition patches, weld boundaries, modify source previews, or alter canonical photographs. All approval flags remain false.
