"""Offline checks for the saved R1-7A lesson 3 and its Markdown export."""
import json
import re
import unittest

from export_lab3 import BOOK, PAGE, REFERENCE, render


class Export(unittest.TestCase):
    def test_preserve_code_and_split_stream(self):
        chunks = ["   first ", "line\n\n", "   ```\n", "  last  \n\n"]
        cell = dict(cell_type="code", execution_count=1, metadata={},
                    source=["if True:\n", "    print('x')\n\n"],
                    outputs=[dict(output_type="stream", name="stdout", text=t) for t in chunks])
        page, assets, transcript = render({"cells": [cell]})
        self.assertIn("```python\nif True:\n    print('x')\n\n```", page)
        self.assertEqual(transcript, "".join(chunks))
        self.assertIn(f"````text\n{transcript}````", page)
        self.assertFalse(assets)

    def test_reject_incomplete_or_failed_run(self):
        cell = dict(cell_type="code", source="lab3.scene()", metadata={"r17a_alt": "桌面"})
        for count, outputs in ((None, []), (1, []), (1, [{"output_type": "error"}])):
            with self.subTest(count=count, outputs=outputs), self.assertRaises(ValueError):
                render({"cells": [dict(cell, execution_count=count, outputs=outputs)]})

    def test_lesson(self):
        page, assets, transcript = render(json.loads(BOOK.read_bytes()))
        if REFERENCE.is_file():
            self.assertEqual(transcript.encode(), REFERENCE.read_bytes())
        self.assertEqual(page.encode(), PAGE.read_bytes())
        self.assertNotIn("base64,", page)
        self.assertEqual(sorted(p.suffix for p in assets), [".mp4"] + [".png"]*3 + [".svg"]*2)
        for i, (path, data) in enumerate(assets.items(), 1):
            if path.suffix == ".mp4":
                self.assertRegex(page, rf'src="\./{re.escape(path.as_posix())}"[^>]*>.*?</video>\n</div>\n\n图 {i}　')
            else:
                self.assertRegex(page, rf"!\[[^\n\]]+\]\(\./{re.escape(path.as_posix())}\)\n\n图 {i}　")
            self.assertEqual(data, (PAGE.parent / path).read_bytes())
        vision_fig = PAGE.parent / "figs/experiment-03/box_vision.png"
        self.assertEqual(vision_fig.read_bytes(), (BOOK.parent / "r17a/recordings/box_vision.png").read_bytes())
        self.assertRegex(page, r"!\[[^\n\]]+\]\(\./figs/experiment-03/box_vision\.png\)\n\n图 7　")


if __name__ == "__main__":
    unittest.main()
