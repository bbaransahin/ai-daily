"""Editorial structure v2: prompt requirements + verification preserved."""
import unittest

import bootstrap  # noqa: F401
import editor


class PromptTest(unittest.TestCase):
    def setUp(self):
        self.prompt = editor.generation_prompt(
            "2026-12-10",
            "[E01] (Test Source | lab | article | 2026-12-01)\n"
            "Title: T\nURL: https://example.com/t\nExcerpt: X")

    def test_leads_with_change_and_connections(self):
        p = self.prompt.lower()
        self.assertIn("what changed", p)
        self.assertIn("how the stories connect", p)

    def test_themes_comparisons_uncertainty(self):
        p = self.prompt.lower()
        self.assertIn("theme", p)
        self.assertIn("source-backed comparison", p)
        self.assertIn("agree, disagree", p)
        self.assertIn("uncertain", p)
        self.assertIn("worth watching", p)
        self.assertIn("missing evidence", p)

    def test_no_generic_boilerplate_or_hype(self):
        self.assertIn("Do NOT write a generic 'Why it matters'", self.prompt)
        for hype in ("game-changing", "revolutionary", "stunning"):
            self.assertIn(hype, self.prompt)  # named only to forbid it
        self.assertIn("without a cited measurement", self.prompt)

    def test_evidence_and_verification_rules_preserved(self):
        for needle in ("Use ONLY the URLs given",
                       "never present retrieval date as event date",
                       "established fact vs reported finding",
                       "## Sources",
                       "Do NOT emit images"):
            self.assertIn(needle, self.prompt)

    def test_system_bans_model_images(self):
        self.assertIn("Do NOT emit images", editor.SYSTEM)


class VerificationPreservedTest(unittest.TestCase):
    def test_verify_and_strip_still_work(self):
        md = ("See [good](https://example.com/a) and "
              "[evil](https://evil.example/x).")
        items = [{"url": "https://example.com/a", "content": "alpha beta",
                  "title": "A"}]
        rep = editor.verify_edition(md, {}, items)
        self.assertEqual(rep["citations"], 1)
        self.assertTrue(any("evil.example" in i for i in rep["issues"]))
        fixed = editor.apply_verification(md, rep)
        self.assertIn("[good](https://example.com/a)", fixed)
        self.assertNotIn("evil.example/x", fixed)

    def test_pipeline_wiring_strips_model_images(self):
        with open("main.py", encoding="utf-8") as f:
            src = f.read()
        self.assertIn("images.policy_filter(markdown)", src)


if __name__ == "__main__":
    unittest.main()
