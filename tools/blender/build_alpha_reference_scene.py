"""Prepare an immutable-reference workspace for ALPHA Agent in Blender.

This script intentionally creates NO face mesh and performs NO image edits.
Run from Blender's Python console or: blender --background --python build_alpha_reference_scene.py
Expected layout:
  assets/alpha-agent-3d/references/REFERENCE-MANIFEST.json
  assets/alpha-agent-3d/references/<five JPG files>
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[2]
REF_DIR = ROOT / "assets" / "alpha-agent-3d" / "references"
MANIFEST = REF_DIR / "REFERENCE-MANIFEST.json"
COLLECTION_NAME = "ALPHA_REFERENCE_PHOTOS_IMMUTABLE"
GENERATED_PREFIX = "ALPHA_REF_"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_and_verify():
    if not MANIFEST.is_file():
        raise FileNotFoundError(f"Missing reference manifest: {MANIFEST}")
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("images"), list) or not data["images"]:
        raise ValueError("Reference manifest must contain a non-empty images array")

    verified = []
    for item in data["images"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid reference manifest entry")
        filename = item.get("filename")
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise ValueError("Reference filename must be a basename")
        path = REF_DIR / filename
        if not path.is_file() or path.is_symlink():
            raise FileNotFoundError(f"Missing or unsafe original reference: {path}")
        actual_size = path.stat().st_size
        actual_hash = sha256(path)
        if actual_size != item.get("bytes") or actual_hash != item.get("sha256"):
            raise ValueError(f"Reference integrity failure: {filename}")
        image = bpy.data.images.load(str(path), check_existing=True)
        image.pack()
        verified.append((item, image))
    return verified


def build_reference_collections(verified):
    root = bpy.data.collections.get(COLLECTION_NAME)
    if root is None:
        root = bpy.data.collections.new(COLLECTION_NAME)
        bpy.context.scene.collection.children.link(root)

    # Delete only objects inside generated reference subcollections. This
    # prevents orphaned objects and .001 duplicates on repeated executions.
    for sub in list(root.children):
        if not sub.name.startswith(GENERATED_PREFIX):
            continue
        for obj in list(sub.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        root.children.unlink(sub)
        bpy.data.collections.remove(sub)

    for index, (item, image) in enumerate(verified, start=1):
        sub = bpy.data.collections.new(
            f"{GENERATED_PREFIX}{index:02d}_{Path(item['filename']).stem}"
        )
        root.children.link(sub)
        empty = bpy.data.objects.new(f"REF_{index:02d}_{Path(item['filename']).stem}", None)
        empty.empty_display_type = "IMAGE"
        empty.data = image
        empty.empty_display_size = 3.0
        empty.empty_image_depth = "FRONT"
        empty.color[3] = 0.65
        empty.location = (0.0, 0.0, 0.0)
        sub.objects.link(empty)
        sub.hide_viewport = index != 1
        sub.hide_render = True

    root["reference_policy"] = "Originals verified by SHA-256; do not edit or replace."
    root["verified_image_count"] = len(verified)


def main():
    verified = load_and_verify()
    build_reference_collections(verified)
    scene = bpy.context.scene
    scene["alpha_reference_status"] = "VERIFIED"
    scene["alpha_reference_count"] = len(verified)
    scene["alpha_geometry_status"] = "NOT_CREATED"
    print(f"ALPHA: verified {len(verified)} original reference images.")
    print("ALPHA: reference workspace prepared; no facial geometry was generated.")


if __name__ == "__main__":
    main()
