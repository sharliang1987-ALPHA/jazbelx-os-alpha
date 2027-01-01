# ALPHA chest surface prototype v0.1

## Purpose
Create a separate quad-surface prototype in which the two breast volumes are
continuous displacements of a torso loft. The prototype is not a pair of attached
spheres and does not replace or edit the existing torso scaffold.

## Source controls
The generator consumes the normalized controls from the supplied ara-character
JSON: `breastSize`, `breastFirmness`, `modifiers.breast-volume-vert`, and
`modifiers.breast/breast-point`. The JSON values are normalized generator
controls, not physical measurements in centimeters.

## Geometry
- 25 sampled vertical rows by 64 circumferential samples by default.
- 1,600 vertices and 1,536 quad faces.
- Breast volume is produced by a smooth analytic displacement on the front half
  of the torso loft.
- The surface is a separate prototype object; the original torso object and
  canonical photographs are not modified.
- Top and bottom boundaries remain open for later torso integration.

## Explicit limitations
- Loft coordinates and displacement field are provisional construction values.
- The prototype is not fitted to the user's three body-reference images.
- No physical circumference, bust projection, waist-to-hip ratio, or other
  centimeter measurement is inferred.
- The prototype does not model nipples/areolae or final inframammary folds.
- It is not a complete torso, a final anatomical surface, or rig-ready topology.
- No Blender scene execution or visual approval is implied by creating this code.

## Required review before acceptance
Compare front, side, rear, and three-quarter views against the canonical body
references. Check the breast-to-ribcage transition, sternum continuity,
inframammary transition, axillary flow, and silhouette. Then test arms-down,
arms-forward, arms-overhead, torso twist, flexion/extension, and breathing poses.
Keep all approval flags false until the actual Blender surface is inspected.
