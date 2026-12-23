"""Cross-module contracts for local, deterministic performance checks."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))


class Integration(unittest.TestCase):
    def test_patch_output_preserves_unedited_content(self):
        import worker

        source = {"a.py": "# untouched\r\n" * 300 + "n=1\r\n"}
        edit = [{"find": "n=1", "replace": "n=2"}]
        with tempfile.TemporaryDirectory() as tmp:
            worker.materialize(Path(tmp), ["a.py"], json.dumps({"a.py": edit}), source)
            self.assertEqual(
                (Path(tmp) / "a.py").read_bytes(),
                source["a.py"].replace("n=1", "n=2").encode(),
            )
        for raw in (
            '{"a.py":[{"find":"n=1","find":"n=1","replace":"n=2"}]}',
            '{"a.py":"new","other":"bad"}',
        ):
            with self.assertRaises(ValueError):
                worker.source_result(["a.py"], raw, source)
        with self.assertRaises(ValueError):
            worker.source_result(["a.py"], json.dumps({"a.py": edit}), {})

    def test_lower_bound_is_not_a_known_total(self):
        import live_budget

        state = dict(
            plan=dict(targetCredits=4),
            final="PM",
            estimate=dict(
                target=4, manager=1, perNode={"A": dict(credits=0.5, stress=0.7)}
            ),
            tasks={"A": dict(status="waiting"), "PM": dict(status="waiting")},
        )
        self.assertTrue(live_budget.snapshot(state)["partial"])
        first = live_budget.snapshot(state, {"credits": 3.5})
        self.assertAlmostEqual(first["remaining"], 0.5)
        self.assertFalse(first["over"])
        self.assertNotIn("projected", first)

    def test_response_size_and_no_transcript(self):
        from result_view import compact_result

        data = dict(
            run="r",
            status="needs_fix",
            revision=1,
            candidate=dict(folder="path", digest="123"),
            excerpts=["PRIVATE" * 1000],
            content="PRIVATE",
            diagnostic=dict(ok=False, summary="PRIVATE\nValueError: invalid"),
        )
        result = compact_result(data)
        self.assertEqual(result["candidate"]["digest"], "123")
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertLess(len(json.dumps(result)), 800)
