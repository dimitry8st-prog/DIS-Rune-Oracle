"""The author rune profile is symbolic and preserves the ten-core contract."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from dis_oracle.adapters import audited_inputs, slavic_runes
from dis_oracle.contracts import CORES, ContractError, digest
from dis_oracle.pipeline import Cycle


ROOT = Path(__file__).resolve().parents[1]
RECEIVED = "2025-12-31T23:00:00Z"
OUTCOME_AT = "2099-01-01T00:00:00Z"
EXPECTED_RUNES = (
    "Мир", "Чернобог", "Алатырь", "Радуга", "Нужда", "Крада", "Треба", "Сила",
    "Ветер", "Берегиня", "Уд", "Леля", "Рок", "Опора", "Даждьбог", "Перун", "Есть", "Исток",
)


def config():
    return {
        "mode": slavic_runes.MODE,
        "profile": slavic_runes.PROFILE,
        "rune": "Берегиня",
        "received_at": RECEIVED,
        "evidence_ref": "SYNTHETIC supplied rune",
    }


def event_manifest(rune="Берегиня"):
    manifest = json.loads((ROOT / "examples/audited_cores/manifest.synthetic.json").read_text(encoding="utf-8"))
    manifest["adapters"] = {"slavic": dict(config(), profile=slavic_runes.EVENT_PROFILE, rune=rune)}
    manifest["event"].update(event_id="SYNTHETIC-slavic-support", question="Will the project get external support?")
    axis = manifest["event"]["axes"][0]
    axis["scenarios"] = [
        {"scenario_id": "A", "criterion": "A signed external support agreement exists by the deadline."},
        {"scenario_id": "B", "criterion": "No signed external support agreement exists by the deadline."},
    ]
    return manifest


class SlavicRunesTests(unittest.TestCase):
    def test_author_catalogue_and_card(self):
        self.assertEqual(set(slavic_runes.THEMES), set(EXPECTED_RUNES))
        card = audited_inputs.card("slavic", "SYNTHETIC-rune-test", config())
        self.assertEqual(card["status"], "ABSTAIN")
        self.assertEqual(card["reason"], "AUTHOR_SYMBOLIC_READING_WITHOUT_FORECAST")
        self.assertEqual(card["protocol_version"], slavic_runes.PROFILE)
        self.assertEqual(card["input_hash"], digest(card["inputs"]))
        self.assertIn("Защита, забота и поддержка", card["interpretation"])
        self.assertEqual(card["raw_result"]["source"], slavic_runes.SOURCE)
        self.assertEqual(card["claims"], [])

    def test_reject_unrecognised_symbols_missing_evidence_and_invalid_time(self):
        for update in ({"rune": "Райдо"}, {"profile": "vedic"}, {"evidence_ref": ""},
                       {"received_at": "2025-12-31T23:00:00"}):
            with self.subTest(update=update), self.assertRaises(ContractError):
                audited_inputs.card("slavic", "SYNTHETIC-rune-test", dict(config(), **update))

    def test_cycle_freezes_symbol_and_preserves_fixed_weight(self):
        manifest = json.loads((ROOT / "examples/audited_cores/manifest.synthetic.json").read_text(encoding="utf-8"))
        manifest["adapters"] = {"slavic": config()}
        manifest["event"]["event_id"] = "SYNTHETIC-author-slavic-rune"
        after_cutoff = dict(manifest, adapters={"slavic": dict(config(), received_at="2026-01-02T00:00:00Z")})
        with TemporaryDirectory() as directory:
            with Cycle(directory, "slavic") as cycle:
                with self.assertRaisesRegex(ContractError, "after registration/fact cutoff"):
                    cycle.start(after_cutoff)
                cycle.start(manifest)
                cycle.review({"claims_by_core": {}})
                original = cycle.freeze()
                comparison = original["frozen"]["comparison"]
                self.assertEqual(set(comparison["cores"]), set(CORES))
                self.assertEqual(comparison["core_weight"], "0.10")
                self.assertEqual(comparison["cores"]["slavic"]["status"], "ABSTAIN")
                self.assertIsNone(comparison["axes"]["target"]["prediction"])
                chain = cycle.journal.verify()
            with Cycle(directory, "slavic") as cycle:
                self.assertEqual(digest(cycle.freeze()), digest(original))
                self.assertEqual(cycle.journal.verify(), chain)

    def test_event_profile_without_reviewed_claim_has_no_vote(self):
        with TemporaryDirectory() as directory, Cycle(directory, "no-claim") as cycle:
            started = cycle.start(event_manifest())
            card, = started["cards"]
            self.assertEqual(card["status"], "OK")
            self.assertEqual(card["protocol_version"], slavic_runes.EVENT_PROFILE)
            self.assertEqual(card["claims"], [])
            cycle.review({"claims_by_core": {}})
            axis = cycle.freeze()["frozen"]["comparison"]["axes"]["target"]
            self.assertIsNone(axis["prediction"])
            self.assertEqual(axis["comparison_coverage_percent"], 0)

    def test_event_profile_replays_every_catalogue_symbol(self):
        with TemporaryDirectory() as directory:
            for rune in EXPECTED_RUNES:
                with self.subTest(rune=rune):
                    manifest = event_manifest(rune)
                    journal_dir = Path(directory) / rune
                    run_id = "SYNTHETIC-" + rune
                    manifest["event"]["event_id"] = run_id
                    with Cycle(journal_dir, run_id) as cycle:
                        card, = cycle.start(manifest)["cards"]
                        self.assertEqual(card["status"], "OK")
                        self.assertEqual(card["claims"], [])
                        self.assertEqual(card["raw_result"]["rune"], rune)
                        self.assertEqual(card["protocol_version"], slavic_runes.EVENT_PROFILE)
                        self.assertEqual(card["interpretation"], f"{rune}. {slavic_runes.THEMES[rune]}")
                        claim = {
                            "claim_id": "synthetic-support-A", "type": "FORECAST",
                            "text": "SYNTHETIC claim exercises the reviewer-selected scenario A.",
                            "source_fragment": slavic_runes.THEMES[rune],
                            "axis_id": "target", "scenario_id": "A", "polarity": "SUPPORT",
                            "review_status": "ACCEPTED", "reviewed_by": "SYNTHETIC reviewer",
                            "reviewed_at": card["raw_result"]["generated_at"],
                        }
                        with self.assertRaisesRegex(ContractError, "claim does not match"):
                            cycle.review({"claims_by_core": {"slavic": [dict(claim, scenario_id="unknown")]}})
                        cycle.review({"claims_by_core": {"slavic": [claim]}})
                        original = cycle.freeze()
                        comparison = original["frozen"]["comparison"]
                        self.assertEqual(set(comparison["cores"]), set(CORES))
                        self.assertEqual(comparison["core_weight"], "0.10")
                        axis = comparison["axes"]["target"]
                        self.assertEqual(axis["prediction"], "A")
                        self.assertEqual(axis["support_percent"], {"A": 10, "B": 0})
                        self.assertEqual(axis["unfilled_percent"], 90)
                        evaluation = cycle.evaluate({
                            "event_id": run_id, "axis_id": "target", "scenario_id": "A",
                            "source": "SYNTHETIC outcome", "observed_at": OUTCOME_AT,
                        }, at=OUTCOME_AT)
                        self.assertTrue(evaluation["eligible_prospective"])
                        self.assertEqual(evaluation["error"], 0)
                        chain = cycle.journal.verify()

                    with Cycle(journal_dir, run_id) as cycle:
                        self.assertEqual(digest(cycle.freeze()), digest(original))
                        self.assertEqual(cycle.journal.verify(), chain)
