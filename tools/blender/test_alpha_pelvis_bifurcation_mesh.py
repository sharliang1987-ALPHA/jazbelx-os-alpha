"""Pure-Python tests for the read-only pelvis patch topology analyzer."""
import unittest
from inspect_alpha_pelvis_bifurcation_mesh import analyze_mesh_topology


def quad_disk():
    # One quad with four boundary edges.
    return analyze_mesh_topology(range(4), [(0,1),(1,2),(2,3),(3,0)], [(0,1,2,3)])


class MeshTopologyTests(unittest.TestCase):
    def test_quad_disk_is_one_component_and_one_boundary(self):
        r = quad_disk()
        self.assertEqual(r["connected_component_count"], 1)
        self.assertEqual(r["boundary_loop_count"], 1)
        self.assertTrue(r["all_faces_quads"])
        self.assertEqual(r["euler_characteristic"], 1)

    def test_detects_nonmanifold_edge(self):
        # Three triangles share edge (0,1).
        edges = [(0,1),(1,2),(2,0),(1,3),(3,0),(1,4),(4,0)]
        faces = [(0,1,2),(1,0,3),(0,1,4)]
        r = analyze_mesh_topology(range(5), edges, faces)
        self.assertEqual(r["nonmanifold_edge_count"], 1)

    def test_detects_loose_edge(self):
        r = analyze_mesh_topology(range(5), [(0,1),(1,2),(2,3),(3,0),(3,4)], [(0,1,2,3)])
        self.assertEqual(r["loose_edge_count"], 1)

    def test_detects_disconnected_components(self):
        r = analyze_mesh_topology(range(8),
            [(0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4)],
            [(0,1,2,3),(4,5,6,7)])
        self.assertEqual(r["connected_component_count"], 2)

    def test_rejects_triangle_in_quad_patch(self):
        r = analyze_mesh_topology(range(4), [(0,1),(1,2),(2,0),(2,3),(3,0)],
                                  [(0,1,2),(0,2,3)])
        self.assertFalse(r["all_faces_quads"])

    def test_does_not_approve_anatomy(self):
        r = quad_disk()
        self.assertFalse(r["anatomy_verified"])
        self.assertFalse(r["approved"])


if __name__ == "__main__":
    unittest.main()
