"""A repair between two hard cuts can leave out the frames of the neighbouring places."""
import unittest

from studio.errors import StudioError
from studio.inspection.repair import without_edge_frames

SCOPE = {"start_frame": "a.png", "end_frame": "b.png", "start_on_cut": True, "end_on_cut": True, "start_time_jump": False,
         "start_state": "a hard cut away from the attached frame at 6.50s (do not continue or repeat that shot); open directly "
                        "on the first planned shot: gloves", "end_state": "end on the last planned shot (X); a hard cut then "
                        "follows to the attached frame at 16.17s, which is not part of this replacement"}


class EdgeFrames(unittest.TestCase):
    def test_frames_and_their_wording_go(self):
        s = without_edge_frames(SCOPE)
        self.assertNotIn("start_frame", s)
        self.assertNotIn("end_frame", s)
        self.assertEqual(s["start_state"], "open directly on the first planned shot: gloves")
        self.assertEqual(s["end_state"], "end on the last planned shot (X)")
        self.assertIn("start_frame", SCOPE)   # the input is not changed

    def test_a_join_inside_a_shot_keeps_its_frame(self):
        with self.assertRaises(StudioError):
            without_edge_frames({**SCOPE, "end_on_cut": False})
