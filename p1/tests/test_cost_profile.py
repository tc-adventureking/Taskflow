import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

import cost_profile


def row(*, context=0, requests=1, tokens=(10, 2, 3), seconds=5, ok=True):
    return {
        "mode": "workspace",
        "model": "m",
        "effort": "medium",
        "kinds": ["code", "test"],
        "ok": ok,
        "tokens": list(tokens),
        "seconds": seconds,
        "contextBytes": context,
        "requestCount": requests,
    }


class CostProfileTests(unittest.TestCase):
    def test_observe_requires_complete_valid_measurement(self):
        meter = {"input": 9, "cached": 2, "output": 3}
        self.assertEqual(
            cost_profile.observe(meter, 2, 4096),
            {"contextBytes": 4096, "requestCount": 2},
        )
        self.assertEqual(cost_profile.observe(None, 2, 4096), {})
        self.assertEqual(cost_profile.observe(meter, 0, 4096), {})
        self.assertEqual(cost_profile.observe(meter, 2, -1), {})
        self.assertEqual(cost_profile.observe({"input": 1}, 2, 4096), {})
        self.assertEqual(
            cost_profile.observe({"input": True, "cached": 0, "output": 0}, 2, 4), {}
        )

    def test_calibrate_selects_context_and_request_buckets(self):
        records = [
            row(context=1000, requests=1, tokens=(10, 2, 3), seconds=4),
            row(context=2000, requests=2, tokens=(20, 4, 5), seconds=6),
            row(context=20000, requests=2, tokens=(999, 999, 999), seconds=99),
            row(context=1000, requests=8, tokens=(888, 888, 888), seconds=88),
            row(context=1000, requests=1, tokens=(777, 777, 777), seconds=77, ok=False),
        ]
        result = cost_profile.calibrate(
            records, ["test", "code"], "m", "medium", "workspace", 1500, requests=2
        )
        self.assertEqual(
            result,
            {"tokens": [20, 4, 5], "seconds": 6, "requestCount": 2, "samples": 1},
        )

    def test_calibrate_uses_medians_and_infers_request_bucket(self):
        records = [
            row(context=20, requests=2, tokens=(10, 2, 4), seconds=4),
            row(context=20, requests=3, tokens=(20, 4, 6), seconds=6),
            row(context=20, requests=12, tokens=(100, 20, 40), seconds=40),
        ]
        result = cost_profile.calibrate(
            records, ["code", "test"], "m", "medium", "workspace", 20
        )
        self.assertEqual(result["requestCount"], 3)
        self.assertEqual(result["samples"], 2)
        self.assertEqual(result["tokens"], [15, 3, 5])
        self.assertEqual(result["seconds"], 5)

    def test_legacy_records_match_smallest_buckets(self):
        legacy = row()
        del legacy["contextBytes"]
        del legacy["requestCount"]
        result = cost_profile.calibrate(
            [legacy], ["test", "code"], "m", "medium", "workspace", 0
        )
        self.assertEqual(
            result,
            {"tokens": [10, 2, 3], "seconds": 5, "requestCount": 1, "samples": 1},
        )
        self.assertIsNone(
            cost_profile.calibrate([legacy], ["code"], "m", "medium", "workspace", 100)
        )

    def test_invalid_and_mismatched_rows_are_ignored(self):
        records = [
            row(tokens=(1, 2), seconds=5),
            row(tokens=(1, -2, 3), seconds=5),
            row(tokens=(1, 2, 3), seconds=float("nan")),
            row(tokens=(1, 2, 3), seconds=5, ok=1),
        ]
        self.assertIsNone(
            cost_profile.calibrate(
                records, ["code", "test"], "m", "medium", "workspace", 0
            )
        )


if __name__ == "__main__":
    unittest.main()
