"""Runs of trays and their directions (api/tray_runs.py)."""
from django.test import SimpleTestCase

from .tray_runs import onward, runs


def flows(run):
    return {m.index: m.flow for m in run}


class TrayRunTests(SimpleTestCase):
    def test_trays_that_do_not_join_are_runs_of_their_own(self):
        found = runs([[(0, 0), (5, 0)], [(0, 3), (5, 3)]])
        self.assertEqual([[m.index for m in r] for r in found], [[0], [1]])

    def test_ends_that_meet_make_one_run(self):
        # Drawn on, and drawn backwards.
        (run,) = runs([[(0, 0), (5, 0)], [(5, 0), (9, 0)], [(9, 4), (9, 0)]])
        self.assertEqual(flows(run), {0: 1, 1: 1, 2: -1})
        self.assertEqual([m.parent for m in run], [None, 0, 1])
        self.assertEqual(run[1].joint, (5.0, 0.0))

    def test_a_tree_of_branches(self):
        (run,) = runs([
            [(0, 0), (20, 0)],
            [(5, 0), (5, 8)],  # away from the trunk
            [(10, 8), (10, 0)],  # drawn towards it
            [(5, 8), (2, 8)],
            [(12, 8), (10, 8)],
        ])
        self.assertEqual(flows(run), {0: 1, 1: 1, 2: -1, 3: 1, 4: -1})
        self.assertEqual(onward(run, 1), [1, 3])
        self.assertEqual(sorted(onward(run, 0)), [0, 1, 2, 3, 4])

    def test_a_loop_ends(self):
        (run,) = runs([
            [(0, 0), (6, 0)], [(6, 0), (6, 6)], [(6, 6), (0, 6)], [(0, 6), (0, 0)],
        ])
        self.assertEqual(len(run), 4)
        self.assertEqual(run[0].index, 0)
        self.assertEqual(flows(run)[1], 1)

    def test_a_crossing_joins_at_one_height_only(self):
        cross = [[(0, 5), (10, 5)], [(4, 0), (4, 12)]]
        self.assertEqual(len(runs(cross, [2700, 2700])), 1)
        self.assertEqual(len(runs(cross, [2700, 2400])), 1)
        self.assertEqual(len(runs(cross, [2700, 2300])), 2)
        # Onwards is the longer part.
        (run,) = runs(cross)
        self.assertEqual(flows(run)[1], 1)
        (run,) = runs([cross[0], [(4, 12), (4, 0)]])
        self.assertEqual(flows(run)[1], -1)

    def test_an_end_on_a_tray_joins_at_any_height(self):
        self.assertEqual(len(runs([[(0, 5), (10, 5)], [(4, 5), (4, 9)]], [2700, -300])), 1)

    def test_trays_side_by_side_do_not_join(self):
        self.assertEqual(len(runs([[(0, 5), (10, 5)], [(2, 5.5), (8, 5.5)]])), 2)
        # In line with a small gap they do.
        self.assertEqual(len(runs([[(0, 5), (10, 5)], [(10.5, 5), (15, 5)]])), 1)

    def test_a_recorded_flow_wins(self):
        polys = [[(0, 0), (5, 0)], [(5, 0), (9, 0)]]
        (run,) = runs(polys, known={1: -1})
        self.assertEqual(flows(run), {1: -1, 0: -1})
        self.assertEqual(run[0].index, 1)
