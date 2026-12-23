import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

import economy
import brief


def meter_entry(input_tokens=1_000_000, rate=1):
    return {
        "meter": {"input": input_tokens, "written": 0, "cached": 0, "output": 0},
        "price": {"credits": [rate, 0, 0]},
        "status": "done",
    }


def read_meter(state, manager):
    state.setdefault("estimate", {"target": 12.34777})
    with patch.object(economy, "host_cost", return_value=manager):
        return economy.refresh_budget(state)


class UsageIntegrationTests(unittest.TestCase):
    def test_refresh_replaces_current_main_session_meter(self):
        state = {"tasks": {}, "previous": {}, "final": "final"}
        manager = {"credits": 3.0, "closed": True}
        state["tasks"]["main"] = meter_entry()
        first = read_meter(state, manager)
        state["tasks"]["main"] = meter_entry()
        second = read_meter(state, manager)
        self.assertEqual(first["nodes"], 1.0)
        self.assertEqual(second["nodes"], 1.0)

    def test_missing_or_lower_meter_preserves_previous_floor_and_partial(self):
        state = {"tasks": {}, "previous": {}, "final": "final"}
        read_meter(state, {"credits": 8.5, "closed": True})
        result = read_meter(state, {"credits": 2, "closed": False})
        self.assertEqual(result["manager"], 8.5)
        self.assertTrue(result["partial"])

    def test_plan_target_controls_remaining(self):
        state = {
            "plan": {"targetCredits": 10},
            "tasks": {"node": meter_entry(2_000_000)},
            "previous": {},
            "final": "final",
        }
        result = read_meter(state, {"credits": 8.5, "closed": True})
        self.assertEqual(result["known"], 10.5)
        self.assertEqual(result["remaining"], -0.5)
        result = read_meter(state, None)
        economy.ledger(state, None)
        for view in (result, state["charges"]):
            self.assertEqual(view["remaining"], -0.5)
            self.assertEqual(view["known"], 10.5)
            self.assertTrue(view["partial"])

    def test_run_totals_and_two_runs_in_one_turn(self):
        for cost in (8.5, 11):
            state = dict(
                plan={},
                turnRef="same",
                final="T3",
                tasks={"T1": meter_entry(2_000_000), "T2": {"status": "running"}},
            )
            view = read_meter(state, {"credits": cost})
            economy.ledger(state, {"credits": cost})
            self.assertEqual(view["known"], cost + 2)
            self.assertEqual(view["known"], state["charges"]["known"])
            self.assertTrue(view["partial"])
            self.assertNotIn("target", view)
            self.assertNotIn("remaining", state["charges"])

    def test_no_explicit_target_has_no_budget_forecast_fields(self):
        state = {
            "estimate": {"targetCredits": 12.34777},
            "tasks": {},
            "previous": {},
            "final": "final",
        }
        result = read_meter(state, {"credits": 1, "closed": True})
        for key in ("target", "remaining", "predicted", "forecast"):
            self.assertNotIn(key, result)

    def test_sensitive_diagnostics(self):
        for message in (
            "ValueError: Authorization: Bearer DEMO_ONLY",
            'ValueError: {"token": "DEMO_ONLY"}',
            'raise ValueError("DEMO_ONLY")',
        ):
            for diagnostic in (message, {"ok": False, "summary": message}):
                result = brief.receipt(
                    {"status": "needs_fix", "diagnostic": diagnostic}
                )
                self.assertNotIn("DEMO_ONLY", repr(result))
        self.assertEqual(
            brief.receipt({"diagnostic": "invalid dimensions"})["diagnostic"],
            "invalid dimensions",
        )

    def test_ledger_and_receipt_are_compact(self):
        state = {
            "tasks": {},
            "previous": {},
            "log": "WHOLE LOG",
            "source": "PRIVATE SOURCE",
        }
        state["estimate"] = {"primary": "test"}
        economy.ledger(state, {"credits": 1, "closed": True})
        ledger_view = state["charges"]
        self.assertEqual(ledger_view["known"], 1)
        receipt = brief.receipt(
            {"log": "WHOLE LOG", "source": "PRIVATE SOURCE", "status": "done"}
        )
        for value in (repr(ledger_view), repr(receipt)):
            self.assertNotIn("WHOLE LOG", value)
            self.assertNotIn("PRIVATE SOURCE", value)


if __name__ == "__main__":
    unittest.main()
