# ALPHA Facial Rig Contract v0.1

Status: schema and Python validator implemented; no production rig profile or
3D model has been authored yet.

## Purpose

Define the minimum stable interface between the ALPHA expression runtime and
an approved facial rig. Renderer-specific names stay inside the rig profile;
the expression runtime continues to use its symbolic vocabulary.

## Required control groups

A compatible profile must expose at least these semantic controls:

- Jaw: `jaw_open`.
- Lips and mouth: funnel, pucker, bilateral smile/frown, upper-lip raise,
  lower-lip depress, and a neutral/rest shape.
- Eyes: independent left/right blink and horizontal/vertical eye aim.
- Brows: bilateral inner raise, outer raise, and lower controls.
- Cheeks: bilateral cheek raise.
- Head: yaw, pitch, and roll.

Control names are stable API identifiers. A renderer adapter may map them to
Blender shape keys, bones, or runtime parameters, but must not silently rename
or reinterpret their meaning.

## Viseme mapping

The rig profile must map the complete v0.1 vocabulary:
`sil, PP, FF, TH, DD, kk, CH, SS, nn, RR, aa, E, I, O, U`.

Each mapping is a list of existing blendshape controls. A viseme cannot point to
a bone or an arbitrary runtime parameter. Multiple visemes may share controls.
The profile does not define phoneme recognition; it only maps supplied viseme
events to approved rig controls.

## Expression mapping

The profile must map:
`neutral, warm, focused, concerned, curious, joyful, surprised`.

Expression maps also reference blendshape controls only. The renderer adapter
is responsible for combining an expression with a viseme without allowing
conflicting values to exceed each control's declared range.

## Bounds and integrity

- Control names are unique and use stable lowercase identifiers.
- Every control has a finite, ordered numeric range bounded to [-10, 10].
- Profile asset paths are relative and cannot traverse outside the model asset
  directory.
- Every viseme and expression reference must resolve to a declared control.
- Unknown fields and unknown vocabulary entries are rejected.
- A profile file must be a regular, non-symlink file.

The JSON Schema is
`docs/3d/schemas/alpha-rig-profile-v0.1.schema.json`.
The standard-library validator is
`tools/alpha-agent/alpha_rig_contract.py`.

## Acceptance boundary

Passing the validator proves only that the profile is structurally compatible.
It does not prove:
- that the referenced files exist or are safe to load;
- that a mesh or skeleton is present;
- that shape keys or bones actually exist in the model;
- that expressions deform naturally;
- that facial likeness matches the approved original photographs;
- that lip sync is perceptually accurate.

Those checks require asset hash verification, Blender inspection, rig binding
tests against a real model, expression renders, and human likeness approval.
The original reference photographs remain immutable and must never be
regenerated, retouched, or substituted.
