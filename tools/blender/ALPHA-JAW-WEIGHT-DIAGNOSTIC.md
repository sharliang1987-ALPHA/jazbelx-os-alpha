# ALPHA Jaw Weight Integrity Diagnostic

This read-only Blender diagnostic checks that each head vertex has finite, in-range, normalized weights across the provisional `CTRL_head` and `CTRL_jaw` groups. It also checks the Armature modifier target and that `CTRL_jaw` is parented to `CTRL_head`.

Run after the provisional binding step:

```bash
blender --background ALPHA_HEAD_BLOCKOUT_v0.1.blend --python tools/blender/validate_alpha_jaw_weights.py
```

The diagnostic does **not** rotate the jaw, modify the mesh, create keyframes, or prove that the face opens correctly. The current head is a continuous coarse blockout without separated jaw topology or approved mouth edge loops. Consequently, a passing weight-integrity report is not evidence of functional jaw articulation.

The stage-aware facial rig validator now requires only the two groups actually created by the current binding stage. Eye and brow groups are reported as deferred, not as missing stage-one failures. Facial shape keys remain pending.
