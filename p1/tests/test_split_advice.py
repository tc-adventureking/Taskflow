import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from split_advice import recommend


def role(files, seconds, credits=1, delivery="workspace"):
    return dict(files=files, seconds=seconds, credits=credits, delivery=delivery)


def choice(goal="均衡", roles=None, credits=5, peak=8):
    return dict(
        goal=goal,
        roles=roles or [role(["a.py"], 8), role(["b.py"], 5)],
        credits=credits,
        peak=peak,
    )


def decision(alternatives=()):
    return dict(
        managerOnly=dict(seconds=20, credits=10), alternatives=list(alternatives)
    )


class RecommendTests(unittest.TestCase):
    def test_independent_groups_can_be_recommended(self):
        result = recommend(decision(), [choice()], {})
        self.assertEqual(result["strategy"], "均衡")
        self.assertEqual(result["workers"], 1)
        self.assertEqual(result["criticalSeconds"], 8)

    def test_dependency_adds_serial_branch_to_critical_path(self):
        facts = {"a.py": {"uses": ["b.py"]}}
        result = recommend(
            decision(), [choice(roles=[role(["a.py"], 8), role(["b.py"], 5)])], facts
        )
        self.assertEqual(result["criticalSeconds"], 13)

    def test_cross_group_cycle_is_not_independently_splittable(self):
        facts = {"a.py": {"uses": ["b.py"]}, "b.py": {"uses": ["a.py"]}}
        result = recommend(decision(), [choice()], facts)
        self.assertEqual(result["strategy"], "solo")

    def test_workspace_requirement_excludes_source_delivery(self):
        result = recommend(
            decision(),
            [choice(roles=[role(["a.py"], 8), role(["b.py"], 5, delivery="source")])],
            {},
            needs_workspace=True,
        )
        self.assertEqual(result["strategy"], "solo")

    def test_only_exhausted_budget_excludes_split(self):
        self.assertEqual(
            recommend(decision(), [choice()], {}, remaining=0)["strategy"], "solo"
        )
        self.assertEqual(
            recommend(decision(), [choice()], {}, remaining=0.001)["strategy"], "均衡"
        )

    def test_no_candidates_is_solo(self):
        result = recommend(decision(), [], {}, remaining=12)
        self.assertEqual(result["strategy"], "solo")
        self.assertNotIn("credits", result)

    def test_existing_survey_coordination_is_added_once(self):
        alt = dict(
            goal="均衡",
            coordination=dict(seconds=4),
            riskAdjustedDelta=2,
            secondsSaved=8,
        )
        result = recommend(decision([alt]), [choice()], {})
        self.assertEqual(result["criticalSeconds"], 12)
        self.assertNotIn("credits", result)


if __name__ == "__main__":
    unittest.main()
