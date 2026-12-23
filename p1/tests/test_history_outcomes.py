import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

import experience


class ExperienceOutcomeTests(unittest.TestCase):
    def state(
        self,
        *,
        delivered=True,
        retries=False,
        failed_validation=False,
        legacy_files=False,
        recoveries=False,
    ):
        final_files = ["manager.py"] if legacy_files else []
        manager = {"contributions": [], "recoveries": []}
        if legacy_files:
            manager["contributions"] = [{"submitted": 2200}]
        if retries:
            manager["recoveries"] = [{"at": 2500}]
        state = {
            "status": "delivered" if delivered else "failed",
            "final": "T5",
            "estimate": {"primary": "model-x"},
            "plan": {
                "nodes": [
                    {
                        "id": "T1",
                        "mode": "codex",
                        "delivery": "workspace",
                        "files": ["src.py"],
                    },
                    {"id": "T5", "mode": "pm", "files": final_files, "needs": ["T1"]},
                ]
            },
            "tasks": {
                "T1": {
                    "started": 1000,
                    "finished": 2000,
                    "status": "done",
                    "model": "model-x",
                    "effort": "high",
                    "meter": {"input": 10, "cached": 2, "output": 4},
                    "requestCount": 3,
                    "contextBytes": 4096,
                    "recoveries": ([{}] if recoveries else []),
                    "validation": ([{"ok": False}] if failed_validation else []),
                },
                "T5": manager,
            },
            "previous": {},
            "events": [{"kind": "integration", "ok": True, "revision": 0, "at": 2100}],
            "finished": 3000,
        }
        return state

    def test_integrate_only_first_pass_success(self):
        rows = experience.rows(self.state())
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["ok"])
        self.assertEqual(rows[0]["mode"], "workspace")

    def test_rework_or_retry_is_not_first_pass(self):
        self.assertFalse(experience.rows(self.state(retries=True))[0]["ok"])
        self.assertFalse(experience.rows(self.state(recoveries=True))[0]["ok"])

    def test_failure_and_legacy_manager_with_files_are_marked(self):
        self.assertFalse(experience.rows(self.state(delivered=False))[0]["ok"])
        rows = experience.rows(self.state(legacy_files=True))
        self.assertTrue(rows)
        self.assertTrue(rows[-1]["ok"])

    def test_fixed_branch_does_not_count_as_first_success(self):
        state = self.state()
        state["events"][0]["ok"] = False
        state["events"].append(dict(kind="integration", at=2300, revision=1, ok=True))
        state["tasks"]["T5"]["contributions"] = [dict(submitted=2200, revision=1)]
        self.assertFalse(experience.rows(state)[0]["ok"])
        state = self.state()
        state["previous"]["T1"] = [dict(state["tasks"]["T1"])]
        self.assertFalse(any(r["ok"] for r in experience.rows(state)))

    def test_observations_keep_dimensions_without_private_path_fields(self):
        row = experience.rows(self.state())[0]
        for field in ("contextBytes", "requestCount"):
            self.assertIn(field, row)
        serialized = repr(row).lower()
        for private in ("path", "prompt", "sourcefile"):
            self.assertNotIn(private, serialized)


if __name__ == "__main__":
    unittest.main()
