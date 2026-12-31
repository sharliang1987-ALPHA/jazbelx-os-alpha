import importlib.util
import sys
import types
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "build_alpha_reference_scene.py"


class FakeCollection:
    def __init__(self, name):
        self.name = name
        self.children = FakeCollectionLinks()
        self.objects = FakeObjectLinks()
        self.properties = {}
        self.hide_viewport = False
        self.hide_render = False

    def __setitem__(self, key, value):
        self.properties[key] = value


class FakeCollectionLinks(list):
    def link(self, collection):
        if collection not in self:
            self.append(collection)

    def unlink(self, collection):
        if collection in self:
            self.remove(collection)


class FakeObjectLinks(list):
    def link(self, obj):
        self.append(obj)


class FakeObject:
    def __init__(self, name, data=None):
        self.name = name
        self.data = data
        self.empty_display_type = None
        self.empty_display_size = None
        self.empty_image_depth = None
        self.color = [1.0, 1.0, 1.0, 1.0]
        self.location = None


class FakeCollections:
    def __init__(self):
        self.items = {}

    def get(self, name):
        return self.items.get(name)

    def new(self, name):
        if name in self.items:
            raise AssertionError(f"duplicate collection: {name}")
        item = FakeCollection(name)
        self.items[name] = item
        return item

    def remove(self, collection):
        self.items.pop(collection.name, None)


class FakeObjects:
    def new(self, name, data=None):
        return FakeObject(name, data)

    def remove(self, obj, do_unlink=False):
        for collection in bpy.data.collections.items.values():
            if obj in collection.objects:
                collection.objects.remove(obj)


class FakeImages:
    def load(self, path, check_existing=True):
        return types.SimpleNamespace(filepath=path, pack=lambda: None)


class FakeScene:
    def __init__(self):
        self.collection = FakeCollection("Scene")
        self.properties = {}

    def __setitem__(self, key, value):
        self.properties[key] = value


bpy = types.SimpleNamespace(
    data=types.SimpleNamespace(
        collections=FakeCollections(),
        objects=FakeObjects(),
        images=FakeImages(),
    ),
    context=types.SimpleNamespace(scene=FakeScene()),
)


def load_script():
    previous = sys.modules.get("bpy")
    sys.modules["bpy"] = bpy
    try:
        spec = importlib.util.spec_from_file_location("alpha_reference_scene_tested", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if previous is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = previous


class BuildReferenceSceneTests(unittest.TestCase):
    def setUp(self):
        bpy.data.collections = FakeCollections()
        bpy.context.scene = FakeScene()
        self.module = load_script()
        self.root = bpy.data.collections.new(self.module.COLLECTION_NAME)
        bpy.context.scene.collection.children.link(self.root)

    def make_verified(self, count=2):
        return [
            ({"filename": f"ref{i}.jpg"}, types.SimpleNamespace(name=f"image{i}"))
            for i in range(1, count + 1)
        ]

    def test_build_creates_one_collection_per_reference(self):
        self.module.build_reference_collections(self.make_verified())
        self.assertEqual(len(self.root.children), 2)
        self.assertEqual(sum(len(c.objects) for c in self.root.children), 2)
        self.assertFalse(self.root.children[0].hide_viewport)
        self.assertTrue(self.root.children[1].hide_viewport)
        self.assertTrue(all(c.hide_render for c in self.root.children))

    def test_rebuild_does_not_leave_duplicate_objects(self):
        self.module.build_reference_collections(self.make_verified())
        self.module.build_reference_collections(self.make_verified())
        self.assertEqual(len(self.root.children), 2)
        self.assertEqual(sum(len(c.objects) for c in self.root.children), 2)
        names = [obj.name for c in self.root.children for obj in c.objects]
        self.assertEqual(len(names), len(set(names)))

    def test_rebuild_preserves_unrelated_subcollection(self):
        unrelated = bpy.data.collections.new("ARTIST_WORK")
        self.root.children.link(unrelated)
        preserved = FakeObject("artist_mesh")
        unrelated.objects.link(preserved)
        self.module.build_reference_collections(self.make_verified())
        self.assertIn(unrelated, self.root.children)
        self.assertIn(preserved, unrelated.objects)

    def test_scene_builder_does_not_claim_geometry(self):
        self.module.build_reference_collections(self.make_verified())
        self.assertEqual(self.root.properties["verified_image_count"], 2)


if __name__ == "__main__":
    unittest.main()
