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


def config():
    return {
        "mode": slavic_runes.MODE,
        "profile": slavic_runes.PROFILE,
        "rune": "Берегиня",
        "received_at": RECEIVED,
        "evidence_ref": "SYNTHETIC supplied rune",
    }


class SlavicRunesTests(unittest.TestCase):
    def test_author_catalogue_and_card(self):
        self.assertEqual(len(slavic_runes.THEMES), 18)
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
