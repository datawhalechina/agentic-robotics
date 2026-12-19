"""Offline checks for R1-7A labs 1–3 notebooks and Markdown exports."""
import json
import unittest

from export_r17a import LABS, render_lab


class ExportAll(unittest.TestCase):
    def test_all_labs_match_saved_pages(self):
        for lab_id, cfg in LABS.items():
            with self.subTest(lab=lab_id):
                page, assets, transcript = render_lab(lab_id, json.loads(cfg["book"].read_bytes()))
                self.assertEqual(page.encode(), cfg["page"].read_bytes())
                self.assertNotIn("base64,", page)
                self.assertNotIn("../docs/", page)
                for path, data in assets.items():
                    self.assertEqual(data, (cfg["page"].parent / path).read_bytes())
                if cfg["reference"] is not None and cfg["reference"].is_file():
                    self.assertEqual(transcript.encode(), cfg["reference"].read_bytes())


if __name__ == "__main__":
    unittest.main()
