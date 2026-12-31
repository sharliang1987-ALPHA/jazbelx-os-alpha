# ALPHA body retopology plan v0.1

## Scope and input
This plan applies only to the body. The current input is the voxel-remeshed object
`ALPHA_Body_Surface_Preview_v0_1`. It is a volume-fusion preview, not a validated
anatomical surface. The plan does not modify the source mesh or create a final mesh.

## Required workflow
1. Inspect the preview in Blender from front, side, back, and three-quarter views.
2. Confirm proportions against the approved body reference data. The ara-character
   values are normalized generator controls, not measured body dimensions.
3. Build a separate retopology mesh over the preview. Keep the preview as a hidden,
   non-destructive guide.
4. Establish continuous quad flow from torso into shoulder and upper arm, and from
   pelvis into thigh. Avoid poles at joint creases and high-deformation regions.
5. Add local loops and supporting loops only where deformation tests demonstrate
   a need; do not add dense loops indiscriminately.
6. Validate mesh structure, then bind a test rig and run controlled pose tests.
7. Approve only after visual inspection of the deformed mesh.

## Region requirements

### Torso and spine
- Longitudinal flow from upper chest through abdomen to pelvis.
- Circumferential loops around ribcage, waist, and pelvis.
- Maintain a gradual transition at the waist; avoid abrupt pinching.
- Back flow must accommodate forward flexion and torso twist.

### Shoulder and axilla
- Continuous topology from chest/back across deltoid into upper arm.
- Shoulder cap loops should wrap the deltoid rather than terminate at the armpit.
- Axilla needs enough topology to compress when the arm lowers and open when raised.
- Keep poles away from the axillary crease and shoulder pivot.

### Elbow and wrist
- Elbow loops should encircle the joint and support flexion without collapsing the
  inner crease or ballooning the outer elbow.
- Forearm loops should support pronation/supination without severe twisting artifacts.
- Wrist loops should transition into the hand without a sudden change in density.

### Pelvis, hip and groin
- Flow from lower abdomen and gluteal region into each thigh.
- Hip loops must support leg lift, extension, and abduction.
- Groin topology must avoid a single crowded pole at the leg-root junction.
- Gluteal loops should preserve volume during hip flexion.

### Knee and ankle
- Knee loops encircle the joint with support for flexion; avoid placing a pole directly
  on the kneecap or inner/outer flexion crease.
- Calf-to-ankle flow narrows gradually.
- Ankle loops transition into the foot and support dorsiflexion/plantarflexion.

### Hands and feet
- Hands require palm volume, wrist transition, thumb webbing, and finger-base loops.
- Feet require heel, instep, toe-base and ankle transitions.
- Do not treat hand/foot ellipsoids as final anatomy; replace them with dedicated
  topology before rigging fingers or toes.

## Minimum deformation test poses
- arms down, 45 degrees, and overhead;
- elbow at approximately 90 degrees;
- forearm pronation and supination;
- torso forward bend and axial twist;
- hip flexion, extension, and abduction;
- knee at approximately 90 degrees;
- ankle dorsiflexion and plantarflexion.

## Acceptance gates
- separate retopology object exists; source preview remains unchanged;
- mesh is connected, manifold, and has no unintended boundary or wire edges;
- quad flow is continuous through all required joint regions;
- no severe collapse, pinching, or volume loss in the listed test poses;
- topology is visually reviewed in Blender;
- rig readiness remains false until all gates pass.

## Explicit exclusions
This plan does not infer unseen anatomy from the normalized JSON controls, does not
claim that the current surface resembles the final character, and does not authorize
final rigging. No Blender execution or visual approval is implied by this document.
