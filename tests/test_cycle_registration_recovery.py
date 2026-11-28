"""Registration keeps the event and the manifest together through process exit."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from dis_oracle.contracts import digest
from dis_oracle.journal import Journal, JournalError
from dis_oracle.pipeline import Cycle


ROOT = Path(__file__).resolve().parents[1]
REGISTERED_AT = "2098-12-30T00:00:00Z"
INTERRUPT_REGISTRATION = """
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from dis_oracle.pipeline import Cycle

manifest = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
calls = 0

def interrupt_before_second_append():
    global calls
    calls += 1
    if calls == 2:
        os._exit(83)
    return sys.argv[3]

with Cycle(sys.argv[1], "interrupted") as cycle:
    with patch("dis_oracle.journal.now_iso", interrupt_before_second_append):
        cycle.start(manifest, at=sys.argv[3])
"""


def manifest(event_id):
    source = ROOT / "examples" / "v0_3" / "manifest.json"
    result = json.loads(source.read_text(encoding="utf-8"))
    result.pop("numeric_study")
    result["adapters"] = {}
    result["event"]["event_id"] = event_id
    return result


class CycleRegistrationRecoveryTests(unittest.TestCase):
    def test_process_exit_between_inserts_leaves_no_partial_registration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prior_manifest = manifest("SYNTHETIC-prior-registration")
            with Cycle(root, "prior") as cycle:
                prior = cycle.start(prior_manifest, at=REGISTERED_AT)
                prior_records = cycle.journal.export()

            requested = manifest("SYNTHETIC-interrupted-registration")
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(requested), encoding="utf-8")
            interrupted = subprocess.run(
                [sys.executable, "-c", INTERRUPT_REGISTRATION, str(root), str(manifest_path), REGISTERED_AT],
                cwd=ROOT, check=False, capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(interrupted.returncode, 83, interrupted.stderr)

            with Cycle(root, "interrupted") as cycle:
                self.assertEqual(cycle.journal.verify(), prior["chain"])
                self.assertEqual(cycle.journal.export(), prior_records)
                registered = cycle.start(requested, at=REGISTERED_AT)
                self.assertEqual(registered["registration"]["manifest"], requested)
                self.assertEqual(cycle.start(requested), registered)

            with Cycle(root, "later") as cycle:
                cycle.start(manifest("SYNTHETIC-following-registration"), at=REGISTERED_AT)
                cycle.review({"claims_by_core": {}})
                self.assertEqual(cycle.freeze(at=REGISTERED_AT)["state"], "ORIGINAL_REPORT")

    def test_legacy_reservation_recovers_only_original_run_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            requested = manifest("SYNTHETIC-legacy-registration")
            event_key = "cycle-event:" + digest(requested["event"]["event_id"])
            with Cycle(tmp, "original") as cycle:
                cycle.journal.append(event_key, {"run_id": "original", "manifest_hash": digest(requested)})
                orphan_records = cycle.journal.export()

            changed = {**requested, "source_refs": ["SYNTHETIC changed input"]}
            with Cycle(tmp, "original") as cycle:
                with self.assertRaisesRegex(JournalError, "requires its original run and manifest"):
                    cycle.start(changed, at=REGISTERED_AT)
                self.assertEqual(cycle.journal.export(), orphan_records)

            with Cycle(tmp, "replacement") as cycle:
                with self.assertRaisesRegex(JournalError, "requires its original run and manifest"):
                    cycle.start(requested, at=REGISTERED_AT)
                self.assertEqual(cycle.journal.export(), orphan_records)

            with Cycle(tmp, "original") as cycle:
                registered = cycle.start(requested, at=REGISTERED_AT)
                self.assertEqual(cycle.journal.export()[:1], orphan_records)
                self.assertEqual(registered["chain"]["records"], 3)
                self.assertEqual(cycle.start(requested), registered)

    def test_batch_conflict_rolls_back_earlier_append(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp) / "journal.sqlite3")
            try:
                original_hash = journal.append("existing", {"value": 1})
                before = journal.export()
                with self.assertRaisesRegex(JournalError, "different content"):
                    journal.append_many((("new", {"value": 2}), ("existing", {"value": 3})))
                self.assertEqual(journal.export(), before)
                self.assertIsNone(journal.get("new"))
                hashes = journal.append_many((("new", {"value": 2}), ("existing", {"value": 1})))
                self.assertEqual(hashes[1], original_hash)
                self.assertEqual(journal.verify(), {"records": 2, "head_hash": hashes[0]})
                self.assertEqual(journal.checkpoint("existing"), {"records": 1, "head_hash": original_hash})
                self.assertIsNone(journal.checkpoint("missing"))
            finally:
                journal.close()
