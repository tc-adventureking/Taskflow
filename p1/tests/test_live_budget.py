import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from live_budget import snapshot


class SnapshotTests(unittest.TestCase):
    def test_measured_attempts_and_stage_are_counted_once(self):
        state = {
            "estimate": {
                "target": 1,
                "manager": 0.2,
                "perNode": {"a": {"credits": 0.2, "stress": 0.4}},
            },
            "tasks": {
                "a": {
                    "meter": {
                        "input": 100_000,
                        "cached": 50_000,
                        "written": 10_000,
                        "output": 20_000,
                    },
                    "price": {"credits": [2, 1, 3]},
                    "status": "running",
                }
            },
            "previous": {
                "a": [
                    {
                        "meter": {
                            "input": 10_000,
                            "cached": 0,
                            "written": 0,
                            "output": 0,
                        },
                        "price": {"credits": [2, 1, 3]},
                    }
                ]
            },
            "stageBudget": {"credits": 0.03, "partial": False},
        }
        # Current .33, previous .02, stage .03 and manager .10.
        got = snapshot(state, {"credits": 0.1})
        self.assertEqual(got["nodes"], 0.35)
        self.assertEqual(got["stages"], 0.03)
        self.assertEqual(got["known"], 0.48)
        self.assertEqual(got["manager"], 0.1)
        self.assertNotIn("reserved", got)
        self.assertNotIn("projected", got)
        self.assertNotIn("target", got)

    def test_completed_node_has_no_reserve_and_negative_remaining_is_kept(self):
        state = {
            "estimate": {
                "target": 0.2,
                "manager": 0,
                "perNode": {"a": {"stress": 0.1}},
            },
            "tasks": {
                "a": {
                    "status": "completed",
                    "meter": {"input": 150_000, "cached": 0, "written": 0, "output": 0},
                    "price": {"credits": [2, 1, 3]},
                }
            },
        }
        state["plan"] = {"targetCredits": 0.2}
        got = snapshot(state, {"credits": 0})
        self.assertNotIn("reserved", got)
        self.assertEqual(got["remaining"], -0.1)
        self.assertTrue(got["over"])

    def test_unknown_manager_and_unmetered_node_are_partial(self):
        state = {
            "estimate": {
                "target": 0.3,
                "manager": 0.1,
                "perNode": {"a": {"credits": 0.25}},
            },
            "tasks": {"a": {"status": "running"}},
        }
        got = snapshot(state)
        self.assertIsNone(got["manager"])
        self.assertTrue(got["partial"])
        self.assertEqual(got["known"], 0)
        self.assertNotIn("reserved", got)
        self.assertNotIn("over", got)

    def test_dsh_cost_is_never_invented(self):
        got = snapshot(
            {"estimate": {"target": 1, "dsh": {"primary": "native"}, "perNode": {}}}
        )
        self.assertEqual(got["known"], 0)
        self.assertNotIn("target", got)
        self.assertTrue(got["partial"])

    def test_input_is_not_mutated(self):
        state = {"estimate": {"target": 1, "perNode": {}}, "tasks": {}}
        before = repr(state)
        snapshot(state)
        self.assertEqual(repr(state), before)


if __name__ == "__main__":
    unittest.main()
