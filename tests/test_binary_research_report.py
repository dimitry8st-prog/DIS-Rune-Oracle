from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from research_stats.binary import binary_report


class BinaryResearchReportTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "schema_version": "dis-time-binary-v1",
            "study_id": "synthetic-time-series",
            "provenance": "SYNTHETIC",
            "slot_ids": ["one", "two", "three", "four", "five", "six", "seven", "eight"],
            "records": [
                {"slot_id": "two", "status": "ELIGIBLE",
                 "prediction_bit": 0, "control_bit": 1, "target_bit": 1},
                {"slot_id": "one", "status": "ELIGIBLE",
                 "prediction_bit": 1, "control_bit": 0, "target_bit": 1},
                {"slot_id": "three", "status": "MISSING_FIXATION"},
                {"slot_id": "four", "status": "MISSING_REVEAL"},
                {"slot_id": "five", "status": "UNKNOWN_OUTCOME", "prediction_bit": 0},
                {"slot_id": "six", "status": "METHOD_ABSTAIN"},
                {"slot_id": "seven", "status": "PROTOCOL_VIOLATION",
                 "reason": "target was drawn early", "prediction_bit": 1, "target_bit": 1},
            ],
        }

    def test_fixed_denominator_retains_failures_without_scoring_apparent_matches(self):
        original = deepcopy(self.data)
        result = binary_report(self.data)
        self.assertEqual(self.data, original)
        self.assertEqual(result["primary"], {
            "denominator": 8, "confirmed_matches": 1, "observed_mismatches": 1, "unscored_slots": 6,
            "possible_matches": {"lower": 1, "upper": 7},
        })
        self.assertEqual(result["verification"], "DECLARED_ELIGIBILITY_NOT_AUTHENTICATED")
        self.assertEqual([row["slot_id"] for row in result["slots"]], self.data["slot_ids"])
        self.assertEqual([row["status"] for row in result["slots"][2:]],
                         ["MISSING_FIXATION", "MISSING_REVEAL", "UNKNOWN_OUTCOME",
                          "METHOD_ABSTAIN", "PROTOCOL_VIOLATION", "NO_RECORD"])
        self.assertEqual(result["slots"][6]["reason"], "target was drawn early")
        self.assertTrue(all(row["method_match"] is None for row in result["slots"][2:]))
        self.assertEqual(result["secondary_paired_control"]["n"], 2)
        self.assertEqual(result["secondary_paired_control"]["mean_method_minus_control"], 0)
        self.data["records"].reverse()
        self.assertEqual(binary_report(self.data), result)

    def test_later_records_change_score_but_do_not_replace_slots(self):
        absent = dict(self.data, records=[])
        pending = binary_report(absent)
        continued = binary_report(self.data)
        self.assertEqual(pending["primary"]["possible_matches"], {"lower": 0, "upper": 8})
        self.assertEqual(pending["status_counts"], {"NO_RECORD": 8})
        self.assertEqual(pending["primary"]["denominator"], continued["primary"]["denominator"])
        self.assertEqual(pending["plan_sha256"], continued["plan_sha256"])
        self.assertEqual([row["slot_id"] for row in continued["slots"]],
                         [row["slot_id"] for row in pending["slots"]])
        replaced = binary_report(dict(absent, slot_ids=[*self.data["slot_ids"][:-1], "replacement"]))
        self.assertEqual(replaced["primary"]["denominator"], pending["primary"]["denominator"])
        self.assertNotEqual(replaced["plan_sha256"], pending["plan_sha256"])

    def test_rejects_unplanned_replacements_duplicates_and_invalid_bits(self):
        for data, message in (
            (dict(self.data, slot_ids=["one", "one"]), "duplicate planned slot"),
            (dict(self.data, records=self.data["records"] * 2), "duplicate or unplanned"),
            (dict(self.data, records=[{"slot_id": "new", "status": "MISSING_REVEAL"}]),
             "duplicate or unplanned"),
            (dict(self.data, records=[{"slot_id": "one", "status": "ELIGIBLE", "target_bit": True}]),
             "must be 0 or 1"),
            (dict(self.data, records=[{"slot_id": "one", "status": "ELIGIBLE", "prediction_bit": 0}]),
             "requires forecast, control and target bits"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                binary_report(data)

    def test_read_only_cli_has_reproducible_input_checksum(self):
        raw = json.dumps(self.data).encode()
        with TemporaryDirectory() as directory:
            source = Path(directory) / "synthetic.json"
            source.write_bytes(raw)
            result = subprocess.run([sys.executable, "-m", "research_stats", "binary-report", str(source)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = dict(binary_report(self.data), input_sha256=sha256(raw).hexdigest())
            self.assertEqual(json.loads(result.stdout), expected)
            self.assertEqual(source.read_bytes(), raw)
