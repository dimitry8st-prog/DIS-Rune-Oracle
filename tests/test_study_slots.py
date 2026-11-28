import unittest

from dis_oracle.study_slots import planned_slots, report_planned_slots, validate_slot_plan


START = "2030-01-01T10:00:00Z"
TARGET = "2030-01-01T12:00:00Z"
LATER_TARGET = "2030-01-01T13:00:00Z"
END = "2030-01-01T14:00:00Z"


def slot(draw, target=TARGET):
    return {"slot_id": f"slot-{draw}", "draw": draw, "target_at": target}


def spec(slots):
    return {"starts_at": START, "ends_at": END, "sample_size": len(slots), "slots": slots}


class StudySlotsTests(unittest.TestCase):
    def test_plan_requires_exact_unique_slots_inside_the_study(self):
        validate_slot_plan({"sample_size": 1})  # Count-only legacy protocol.
        validate_slot_plan(spec([slot(100), slot(101, END)]))
        invalid = (
            {**spec([slot(100)]), "sample_size": 2},
            spec([slot(100), {**slot(101), "slot_id": "slot-100"}]),
            spec([slot(100), {**slot(100), "slot_id": "another-id"}]),
            spec([slot(100, START)]),
            spec([slot(100, "2030-01-01T14:00:01Z")]),
            spec([slot(100, "2030-01-01T12:00:00")]),
            spec([{**slot(100), "draw": True}]),
            spec([{**slot(100), "unexpected": "SYNTHETIC"}]),
        )
        for plan in invalid:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                validate_slot_plan(plan)

    def test_same_number_can_be_planned_once_per_game(self):
        hunt = {"game": "hunt", "spec": spec([slot(100)])}
        lotto = {"game": "four_of_twenty", "spec": spec([slot(100)])}
        self.assertEqual(set(planned_slots({"first": hunt, "second": lotto})),
                         {"hunt:100", "four_of_twenty:100"})
        with self.assertRaisesRegex(ValueError, "already assigned"):
            planned_slots({"first": hunt, "second": hunt})

    def test_every_slot_is_preserved_and_classified_at_deadline(self):
        slots = [slot(draw, LATER_TARGET if draw in (100, 101, 109) else TARGET)
                 for draw in range(100, 110)]
        plan = planned_slots({"study": {"game": "hunt", "spec": spec(slots)}})
        bound_forecast = {"study_id": "study", "target_at": "2030-01-01T15:00:00+03:00"}
        rows = report_planned_slots(
            plan, now=TARGET,
            forecasts={**{f"hunt:{draw}": bound_forecast for draw in range(103, 108)},
                       "hunt:108": {**bound_forecast, "study_id": "other-study"}},
            attempts={"hunt:101": {}, "hunt:102": {}, "hunt:109": {"reason": "UNRECOVERABLE_REGISTRATION"}},
            trials={"hunt:104": {"scores": {"random": [1, 2]}}, "hunt:106": {"source_conflict": True}},
            excluded={"hunt:105": {"reason": "RECEIVED_BEFORE_TARGET"}},
            cancellations={"hunt:107": {"reason": "SYNTHETIC cancellation"}},
        )
        self.assertEqual([row["slot_id"] for row in rows], [s["slot_id"] for s in slots])
        self.assertEqual([row["status"] for row in rows], [
            "SCHEDULED", "PENDING_FORECAST", "MISSED", "PENDING_OUTCOME", "SCORED",
            "EXCLUDED", "EXCLUDED", "CANCELLED", "EXCLUDED", "EXCLUDED",
        ])
        self.assertEqual(rows[5]["reason"], "RECEIVED_BEFORE_TARGET")
        self.assertEqual(rows[6]["reason"], "OUTCOME_SOURCE_CONFLICT")
        self.assertEqual(rows[8]["reason"], "FORECAST_DOES_NOT_MATCH_SLOT")

        self.assertEqual(rows[9]["reason"], "UNRECOVERABLE_REGISTRATION")
