# ALPHA eye and mouth detail blockout

Run after the neutral head and facial feature blockout scripts:
```bash
blender --background ALPHA_HEAD_BLOCKOUT_v0.1.blend --python tools/blender/add_alpha_face_detail_blockout.py
```

The script adds two provisional eyeball volumes, two polygonal eyelid-rim guide meshes, and a mouth-cavity guide volume. The eyelid rims are static meshes; they do not blink. The mouth cavity is a visual placeholder; it is not a true mouth opening and is not driven by a jaw.

All coordinates are scaffold defaults, not measurements from ALPHA's photographs. The script does not create iris/pupil materials, eyelid deformation, teeth, tongue, jaw topology, shape keys, or an armature. It does not load or modify reference photographs. Review and reshape all geometry against the canonical images before calling it an ALPHA likeness.
