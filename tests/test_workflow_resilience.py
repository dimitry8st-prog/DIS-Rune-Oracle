"""Process interruption and recovery using only synthetic journals."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from dis_oracle.contracts import digest
from dis_oracle.journal import Journal
from dis_oracle.pipeline import Cycle
from dis_oracle.workflow import Workflow


TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "examples" / "workflow" / "manifest.json"
TEMPLATE = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
FIELDS = [[1, 2, 3, 4], [5, 6, 7, 8]]
STUDY = "SYNTHETIC-resilience"
EXIT_CODES = {"during-registration": 91, "before-main-commit": 92, "after-main-commit": 93}


def forecast(workflow, draw, target, template=TEMPLATE):
    with patch("dis_oracle.pipeline.now_iso", workflow.clock):
        return workflow.forecast("hunt", draw, target, template=template, study_id=STUDY)


def crash_forecast(path, now, target, point):
    exit_code = EXIT_CODES[point]
    append_many, append = Journal.append_many, Workflow._append

    def interrupt_registration(journal, records):
        entries = tuple(records)
        if any(key.startswith("cycle-event:") for key, _ in entries):
            journal.connection.create_function("exit_after_event_insert", 0, lambda: os._exit(exit_code))
            journal.connection.execute(
                "CREATE TEMP TRIGGER crash_event AFTER INSERT ON entries "
                "WHEN NEW.record_key LIKE 'cycle-event:%' BEGIN SELECT exit_after_event_insert(); END"
            )
        return append_many(journal, entries)

    def interrupt_main_append(workflow, kind, key, payload):
        if kind == "forecast":
            os._exit(exit_code)
        return append(workflow, kind, key, payload)

    hold = nullcontext()
    if point == "during-registration":
        hold = patch.object(Journal, "append_many", interrupt_registration)
    elif point == "before-main-commit":
        hold = patch.object(Workflow, "_append", interrupt_main_append)
    with Workflow(path, _clock=lambda: now) as workflow, hold:
        forecast(workflow, 100, target)
        if point == "after-main-commit":
            os._exit(exit_code)
    raise AssertionError("child did not reach the intended interruption")


def cycle_records(database):
    with Cycle(str(database) + ".cycles", "workflow-hunt-100") as cycle:
        return cycle.journal.export()


class WorkflowResilienceTests(unittest.TestCase):
    def initialise(self, path):
        wall = datetime.now(timezone.utc)
        self.now = wall.isoformat()
        start = (wall + timedelta(minutes=1)).isoformat()
        self.targets = {i: (wall + timedelta(hours=i - 98)).isoformat() for i in range(100, 103)}
        with self.workflow(path) as workflow:
            workflow.register({
                "study_id": STUDY, "hypothesis": "SYNTHETIC recovery", "game": "hunt",
                "method": "lottery-rune-hash-v2", "metric": "within_field_hits", "control": "random",
                "sample_size": len(self.targets), "starts_at": start,
                "ends_at": (wall + timedelta(hours=5)).isoformat(),
                "slots": [{"slot_id": f"s{draw}", "draw": draw, "target_at": target}
                          for draw, target in self.targets.items()],
            })
            workflow.ingest("hunt", 99, FIELDS, "SYNTHETIC history")
            chain = workflow.verify()
        self.now = start
        return chain

    def workflow(self, path):
        return Workflow(path, _clock=lambda: self.now)

    def run_child(self, path, point):
        child = subprocess.run([
            sys.executable, "-c", "import sys; from tests.test_workflow_resilience import crash_forecast; "
            "crash_forecast(*sys.argv[1:])", str(path), self.now, self.targets[100], point,
        ], capture_output=True, text=True, timeout=15)
        self.assertEqual(child.returncode, EXIT_CODES[point], child.stderr)

    def restore(self, path, destination):
        backup = destination.parent / "snapshot"
        with self.workflow(path) as workflow:
            before = workflow.report()
            snapshot = workflow.backup(backup)
        restored = Workflow.restore(backup, destination)
        self.assertEqual(restored["workflow_chain"], snapshot["workflow_chain"])
        self.assertEqual(restored["journal_chains"], snapshot["journal_chains"])
        self.assertEqual(restored["manifest_hash"], snapshot["manifest_hash"])
        restored_path = Path(restored["database"])
        with self.workflow(restored_path) as workflow:
            self.assertEqual(workflow.report(), before)
        return restored_path

    def test_retry_after_each_process_interruption_and_restore(self):
        for point in EXIT_CODES:
            with self.subTest(point=point), TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / "live" / "workflow.sqlite3"
                initial_chain = self.initialise(path)
                self.run_child(path, point)
                records = cycle_records(path)
                receipt = records[0]
                self.assertEqual(receipt["record_key"], "workflow-attempt:hunt:100")
                if point == "during-registration":
                    self.assertEqual(len(records), 1)
                lost_response = point == "after-main-commit"
                with self.workflow(path) as workflow:
                    ledger_forecast = workflow.lookup("hunt", 100)["forecast"]
                    self.assertEqual(ledger_forecast is not None, lost_response)
                    self.assertEqual(workflow.verify()["records"], initial_chain["records"] + int(lost_response))
                    slots = workflow.report()["study_slots"]
                    self.assertEqual(slots[0]["status"], "PENDING_OUTCOME" if lost_response else "PENDING_FORECAST")
                restored = self.restore(path, root / "restored")
                self.assertEqual(cycle_records(restored), records)
                with self.workflow(restored) as workflow:
                    changed = {**TEMPLATE, "source_refs": ["SYNTHETIC different request"]}
                    with self.assertRaisesRegex(ValueError, "different template|different inputs"):
                        forecast(workflow, 100, self.targets[100], changed)
                    with patch.object(Workflow, "_random_control", side_effect=AssertionError("redraw")):
                        result = forecast(workflow, 100, self.targets[100])
                    symbolic = result["methods"]["lottery-rune-hash-v2"]
                    self.assertEqual(result["methods"]["random"], receipt["payload"]["control"])
                    self.assertEqual(result["methods"]["frequency100-v1"], receipt["payload"]["baseline"])
                    self.assertEqual(cycle_records(restored)[:len(records)], records)
                    with Cycle(str(restored) + ".cycles", "workflow-hunt-100") as cycle:
                        self.assertEqual(cycle._get("registered")["manifest"], receipt["payload"]["manifest"])
                        self.assertEqual(digest(cycle.freeze()), symbolic["original_report_hash"])
                    if lost_response:
                        self.assertEqual(result, ledger_forecast)
                    fixed = workflow.verify()
                    self.now = self.targets[100]
                    self.assertEqual(forecast(workflow, 100, self.targets[100]), result)
                    self.assertEqual(workflow.verify(), fixed)
                    outcome = workflow.ingest("hunt", 100, FIELDS, "SYNTHETIC outcome")
                    self.assertEqual(workflow.ingest("hunt", 100, FIELDS, "SYNTHETIC repeated outcome"), outcome)
                    forecast(workflow, 101, self.targets[101])
                    self.now = self.targets[101]
                    workflow.ingest("hunt", 101, FIELDS, "SYNTHETIC next slot")
                    self.assertEqual([slot["status"] for slot in workflow.report()["study_slots"]],
                                     ["SCORED", "SCORED", "SCHEDULED"])

    def test_missed_pending_and_completed_slots_survive_restore(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "live" / "workflow.sqlite3"
            self.initialise(path)
            self.run_child(path, "before-main-commit")
            with self.workflow(path) as workflow:
                before = workflow.verify()
                with self.assertRaisesRegex(ValueError, "receipt precedes declared target"):
                    workflow.ingest("hunt", 100, FIELDS, "SYNTHETIC premature outcome")
                self.assertEqual(workflow.verify(), before)
                self.now = self.targets[100]
                with self.assertRaisesRegex(ValueError, "deadline passed"):
                    forecast(workflow, 100, self.targets[100])
                with self.assertRaisesRegex(ValueError, "not a registered study slot"):
                    forecast(workflow, 103, self.targets[101])
                forecast(workflow, 101, self.targets[101])
                forecast(workflow, 102, self.targets[102])
                self.now = self.targets[102]
                workflow.ingest("hunt", 102, FIELDS, "SYNTHETIC completed slot")
                report = workflow.report()
                self.assertEqual([slot["slot_id"] for slot in report["study_slots"]], ["s100", "s101", "s102"])
                self.assertEqual([slot["status"] for slot in report["study_slots"]],
                                 ["MISSED", "PENDING_OUTCOME", "SCORED"])
                self.assertEqual(report["study_summaries"][0]["sample_size"], 3)
                self.assertTrue(report["study_summaries"][0]["enrollment_closed"])
                self.assertEqual(report["unfinished_forecasts"], [])  # Listed once, in study_slots.
            self.restore(path, root / "restored")

    def test_legacy_event_marker_without_manifest_stays_visible(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workflow.sqlite3"
            initial = self.initialise(path)
            run = "workflow-hunt-100"
            with Cycle(str(path) + ".cycles", run) as cycle:
                cycle.journal.append("cycle-event:" + digest("hunt-100"), {
                    "run_id": run, "manifest_hash": digest(TEMPLATE),
                })
            existing = cycle_records(path)
            with self.workflow(path) as workflow, patch.object(
                    Workflow, "_random_control", side_effect=AssertionError("redraw of legacy attempt")):
                with self.assertRaisesRegex(ValueError, "UNRECOVERABLE_REGISTRATION"):
                    forecast(workflow, 100, self.targets[100])
                slot = workflow.report()["study_slots"][0]
                self.assertEqual((slot["slot_id"], slot["status"], slot["reason"]),
                                 ("s100", "EXCLUDED", "UNRECOVERABLE_REGISTRATION"))
                self.assertEqual(workflow.verify(), initial)
            self.assertEqual(cycle_records(path), existing)

    def test_concurrent_retries_return_one_forecast_and_reject_changes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workflow.sqlite3"
            initial = self.initialise(path)
            self.run_child(path, "before-main-commit")
            original = cycle_records(path)
            barrier = Barrier(3, timeout=10)

            def retry(template):
                with self.workflow(path) as workflow:
                    barrier.wait()
                    return workflow.forecast("hunt", 100, self.targets[100], template=template, study_id=STUDY)

            changed = {**TEMPLATE, "source_refs": ["SYNTHETIC different concurrent request"]}
            with patch("dis_oracle.pipeline.now_iso", lambda: self.now), ThreadPoolExecutor(max_workers=3) as pool:
                one, conflict, two = (pool.submit(retry, template) for template in (TEMPLATE, changed, TEMPLATE))
                self.assertEqual(one.result(timeout=15), two.result(timeout=15))
                with self.assertRaisesRegex(ValueError, "different template|different inputs"):
                    conflict.result(timeout=15)
            self.assertEqual(cycle_records(path), original)
            with self.workflow(path) as workflow:
                self.assertEqual(workflow.verify()["records"], initial["records"] + 1)
