# ALPHA Head Topology Preflight

This is a read-only preflight for the current head blockout. It reports vertex/edge/face counts, boundary edges, wire edges, non-manifold edges, and connected components. It does not modify the mesh.

Run in Blender:

```bash
blender --background ALPHA_HEAD_BLOCKOUT_v0.1.blend --python tools/blender/validate_alpha_head_topology.py
```

A clean closed surface is only a mesh-integrity result. It does not prove facial topology, mouth loops, a separated jaw, or articulation. The current ring-based head scaffold is one continuous closed surface and has no explicit jaw seam. The jaw-weight diagnostic therefore cannot establish a functioning jaw.

Before jaw animation, the modeling stage must create a reviewed mouth perimeter and a jaw separation/interface with deliberate deformation loops, then validate manifoldness, normals, and connected components. The seam must be modeled intentionally; this preflight never creates it automatically.
