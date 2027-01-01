import math
import unittest
from analyze_alpha_exported_boundary_loops import resample_closed, register, nearest_summary, analyze

class BoundaryExportAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.square=[(0.,0.,0.),(1.,0.,0.),(1.,1.,0.),(0.,1.,0.)]

    def test_resampling_returns_requested_count(self):
        self.assertEqual(len(resample_closed(self.square,32)),32)

    def test_registration_finds_same_cycle(self):
        shifted=self.square[2:]+self.square[:2]
        result=register(resample_closed(self.square,32),resample_closed(shifted,32))
        self.assertAlmostEqual(result["rms_distance_world"],0.0,places=9)

    def test_registration_finds_reversed_cycle(self):
        reversed_loop=list(reversed(self.square))
        result=register(resample_closed(self.square,32),resample_closed(reversed_loop,32))
        self.assertAlmostEqual(result["rms_distance_world"],0.0,places=9)
        self.assertEqual(result["direction"],-1)

    def test_nearest_distance_detects_translation(self):
        moved=[(x,y,z+2.0) for x,y,z in self.square]
        result=nearest_summary(self.square,moved)
        self.assertAlmostEqual(result["minimum_pair_distance_world"],2.0)

    def test_analyze_keeps_approval_closed(self):
        loops={"pelvis":self.square*8,"left_thigh":self.square*6,"right_thigh":self.square*6}
        report=analyze(loops)
        self.assertFalse(report["patch_created"])
        self.assertFalse(report["anatomy_verified"])
        self.assertEqual(report["boundary_counts"]["pelvis"],32)

if __name__=="__main__": unittest.main()
