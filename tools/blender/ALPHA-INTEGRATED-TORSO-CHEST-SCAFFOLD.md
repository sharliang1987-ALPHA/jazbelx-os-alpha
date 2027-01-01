# ALPHA integrated torso/chest quad scaffold v0.1

## Purpose
Provide one continuous provisional torso surface with chest volume represented as
a smooth displacement of the front torso surface. This avoids attaching separate
breast primitives and avoids maintaining a disconnected chest-only duplicate.

## Parameter source
The builder consumes these normalized controls from the supplied ara-character
JSON: `breastSize=0.50`, `breastFirmness=0.50`,
`modifiers.breast-volume-vert=0.67`, and
`modifiers.breast/breast-point=0.43`. These are generator controls, not
centimeter measurements.

## Mesh construction
- 49 vertical rows and 64 circumferential samples by default.
- 3,136 vertices and 3,072 quad faces.
- Chest volume is a smooth front-surface displacement.
- The top and bottom boundaries remain open for future neck and pelvis transitions.
- A new object is created; the existing torso and limb scaffolds are not edited.

## Scope limits
The underlying torso loft still uses provisional radii. Breast displacement
amplitudes and falloff are also provisional. This is not a photo-fitted or
anatomically approved surface. It does not complete shoulder/axilla, pelvis,
groin, gluteal, neck, hand, or foot topology. No Blender execution or visual
inspection is implied by this code commit.

## Review gates
Compare front, side, rear, and three-quarter views against the body references.
Check chest projection and silhouette, sternum continuity, under-breast
transition, axillary flow, and torso-to-waist transition. Then run deformation
tests before approving topology or rig readiness. All approval flags remain false.
