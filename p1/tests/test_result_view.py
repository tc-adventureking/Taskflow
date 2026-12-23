import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from result_view import compact_result


class CompactResultTests(unittest.TestCase):
    def test_preserves_allow_list_and_drops_unapproved_fields(self):
        payload = {
            "run": "r1",
            "version": 3,
            "status": "delivered",
            "revision": 4,
            "task": "task-x",
            "node": "T2",
            "ticket": "t1",
            "final": "candidate",
            "file": "out.py",
            "after": {"seq": 2},
            "files": ["a.py"],
            "next": "continue",
            "preflight": {"ok": True},
            "validation": {"ok": True},
            "candidate": {
                "folder": "candidate",
                "digest": "abc",
                "hostHelper": True,
                "prompt": "private",
            },
            "workspace": {"folder": "work", "files": ["a.py"], "log": "private"},
            "progress": {
                "elapsedSeconds": 2,
                "targetCredits": 10,
                "charges": [1],
                "prompt": "private",
            },
            "budgetLive": {"credits": 8},
            "concerns": ["review this"],
            "managerPhase": {
                "status": "done",
                "model": "m",
                "effort": "low",
                "cost": 1,
                "seconds": 4,
                "log": "private",
            },
            "prompt": "nested private source",
            "logs": ["do not expose"],
        }
        view = compact_result(payload)
        self.assertEqual(view["run"], "r1")
        self.assertEqual(
            view["candidate"],
            {"folder": "candidate", "digest": "abc", "hostHelper": True},
        )
        self.assertEqual(view["workspace"], {"folder": "work", "files": ["a.py"]})
        self.assertEqual(
            view["progress"], {"elapsedSeconds": 2, "targetCredits": 10, "charges": [1]}
        )
        self.assertEqual(
            view["managerPhase"],
            {"status": "done", "model": "m", "effort": "low", "cost": 1, "seconds": 4},
        )
        self.assertNotIn("prompt", view)
        self.assertNotIn("logs", view)

    def test_diagnostics_keep_fields_and_only_compact_failed_summary(self):
        private = "Traceback (most recent call last):\n  File \"C:\\private\\source.py\", line 9\n    SECRET = 'never show'\nRuntimeError: password=hunter2 failed at C:\\private\\source.py token=abc123"
        result = compact_result(
            {
                "integration": {
                    "ok": False,
                    "code": 7,
                    "tests": 2,
                    "filesOnly": True,
                    "summary": private,
                    "logs": private,
                    "prompt": private,
                },
                "diagnostic": {
                    "ok": True,
                    "code": 0,
                    "tests": 4,
                    "filesOnly": False,
                    "summary": private,
                },
            }
        )
        self.assertEqual(result["integration"]["exceptionType"], "RuntimeError")
        self.assertIn("[redacted]", result["integration"]["summary"])
        self.assertNotIn("hunter2", str(result))
        self.assertNotIn("source.py", str(result))
        self.assertNotIn("never show", str(result))
        self.assertEqual(
            result["diagnostic"],
            {"ok": True, "code": 0, "tests": 4, "filesOnly": False},
        )

    def test_empty_and_non_dict_inputs(self):
        self.assertEqual(compact_result(None), {})
        self.assertEqual(
            compact_result({"logs": "private", "integration": "bad-shape"}), {}
        )


if __name__ == "__main__":
    unittest.main()
