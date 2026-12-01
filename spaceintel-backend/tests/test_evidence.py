import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.evidence import NO_EVIDENCE, LEGACY_UNVERIFIED, document_excerpts, safe_history_answer, supported_passages


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.chunks = [{"chunk": {"filename": "moon.pdf", "page_number": 2,
                                  "text": "The lunar lander touched down in August 2023. The rover weighed 26 kilograms."}}]

    def test_answer_contains_only_document_passage_and_source(self):
        result = supported_passages("When did the lunar lander touch down?", self.chunks)
        self.assertIn("The lunar lander touched down in August 2023.", result["answer"])
        self.assertIn("Source: moon.pdf, page 2", result["answer"])
        self.assertNotIn("September", result["answer"])
        self.assertTrue(all(fact["supported"] for fact in result["fact_check"]))
        self.assertEqual(result["sources"][0]["text"], "The lunar lander touched down in August 2023.")

    def test_missing_evidence_abstains(self):
        result = supported_passages("What was the launch cost?", self.chunks)
        self.assertEqual(result["answer"], NO_EVIDENCE)
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["fact_check"], [])
        budget = supported_passages("What was the lunar lander launch budget?", self.chunks)
        self.assertEqual(budget["answer"], NO_EVIDENCE)

    def test_summary_uses_literal_passages(self):
        result = document_excerpts(self.chunks)
        self.assertEqual(len(result["sources"]), 2)
        for source in result["sources"]:
            self.assertIn(source["text"], self.chunks[0]["chunk"]["text"])

    def test_old_unverified_history_is_masked(self):
        self.assertEqual(safe_history_answer("The mission cost $10 billion."), LEGACY_UNVERIFIED)
        self.assertEqual(safe_history_answer(NO_EVIDENCE), NO_EVIDENCE)
        excerpt = document_excerpts(self.chunks)["answer"]
        self.assertEqual(safe_history_answer(excerpt), excerpt)


if __name__ == "__main__":
    unittest.main()
