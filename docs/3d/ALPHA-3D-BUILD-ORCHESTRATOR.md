# ALPHA 3D Build Orchestrator

Status: first supervised execution component added; not yet wired into the
ALPHA AGENT API or desktop capability registry.

## Purpose

Provide a narrow execution boundary between ALPHA's future build planner and
the Blender scripts already present in the repository. The caller can request
only named operations. It cannot provide a Python script path, shell command,
environment variables, or arbitrary Blender arguments.

## Current allowlist

- body_blockout -> build_alpha_body_blockout.py
- face_blockout -> build_alpha_face_blockout.py
- face_features_blockout -> add_alpha_face_feature_blockout.py
- face_details_blockout -> add_alpha_face_detail_blockout.py

Only operations whose script exists in the configured scripts directory are
reported by available_operations(). Existing scripts may require newer Blender
APIs and may not run on the legacy Blender available on the Pentium system.

## Safety and output

- Blender executable and script directory are administrator-configured.
- subprocess is invoked with an argument array and shell=False.
- Each job receives a unique private workspace directory.
- Execution has a hard wall-clock timeout and post-run log/artifact size checks.
- Job reports distinguish completed from failed process execution.
- A completed process is not proof of valid anatomy, identity likeness,
  manifold topology, rig deformation, or export correctness.
- Artifacts are never promoted to the active ALPHA model automatically.

## Not implemented yet

- Agent API / capability-registry integration and approval UX.
- OS-level CPU, memory, and process-count cgroups; timeout and output checks
  are not a substitute for those controls.
- Build operations that accept validated source assets or geometry parameters.
- Automated mesh/rig validation pipeline and artifact promotion workflow.
- A production Blender installation and end-to-end execution on the target
  build host.

## Test

Run with the module directory on PYTHONPATH:

```sh
PYTHONPATH=tools/alpha-agent python3 -m unittest discover -s tools/alpha-agent/tests -p 'test_alpha_3d_build_orchestrator.py' -v
```
