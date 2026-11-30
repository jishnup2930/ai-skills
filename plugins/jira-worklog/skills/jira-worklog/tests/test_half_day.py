"""Half-day leave halves the day's target; half to a full day is fine."""

import unittest

from fakes import WEEK, config, raw_input, raw_log
from audit_worklogs import plan_document, run_audit
from validate_corrections import check_day_room, ApprovalError

H = 3600


def friday(seconds: int):
    days = [raw_log(str(i), f"2026-10-{d}T09:00", 7 * H) for i, d in enumerate(["26", "27", "28", "29"])]
    return raw_input({"PROJ-1": [*days, raw_log("9", "2026-10-30T09:00", seconds)]})


class HalfDayTests(unittest.TestCase):
    def audit(self, seconds: int):
        return run_audit(friday(seconds), config(half_day_leave=["2026-10-30"]), *WEEK)

    def test_four_hours_on_half_day_is_fine(self):
        result = self.audit(4 * H)
        self.assertEqual(result.days[4].status, "HALF DAY")
        self.assertEqual([f for f in result.findings if f.work_date and f.work_date.day == 30], [])

    def test_exactly_half_and_full_day_are_fine(self):
        self.assertEqual(self.audit(int(3.5 * H)).days[4].status, "HALF DAY")
        self.assertEqual(self.audit(7 * H).days[4].status, "HALF DAY")

    def test_under_half_is_below_half_target(self):
        result = self.audit(2 * H)
        below = [f for f in result.findings if f.kind == "BELOW_TARGET"]
        self.assertEqual(len(below), 1)
        self.assertIn("of 3.50h", below[0].message)

    def test_above_full_day_still_flagged(self):
        self.assertEqual(self.audit(8 * H).days[4].status, "ABOVE TARGET")

    def test_create_cannot_exceed_half_day_target(self):
        plan = plan_document(self.audit(2 * H))
        self.assertEqual(plan["half_day_leave"], ["2026-10-30"])

        class Op:
            operation = "create"
            new_values = {"started": "2026-10-30T14:00:00.000+0530", "duration_seconds": 2 * H}
        with self.assertRaises(ApprovalError):
            check_day_room(Op(), plan, {})
        Op.new_values = {**Op.new_values, "duration_seconds": int(1.5 * H)}
        self.assertEqual(check_day_room(Op(), plan, {}), "2026-10-30")


if __name__ == "__main__":
    unittest.main()
