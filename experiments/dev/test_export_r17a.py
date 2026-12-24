"""Offline checks for R1-7A labs 1–7 notebooks and Markdown exports."""
import json
import re
import unittest

from export_r17a import LABS, render_lab


class ExportR17A(unittest.TestCase):
    def test_preserve_code_and_split_stream(self):
        chunks = ["   first ", "line\n\n", "   ```\n", "  last  \n\n"]
        cell = dict(cell_type="code", execution_count=1, metadata={},
                    source=["if True:\n", "    print('x')\n\n"],
                    outputs=[dict(output_type="stream", name="stdout", text=t) for t in chunks])
        page, assets, transcript = render_lab(3, {"cells": [cell]})
        self.assertIn("```python\nif True:\n    print('x')\n\n```", page)
        self.assertEqual(transcript, "".join(chunks))
        self.assertIn(f"````text\n{transcript}````", page)
        self.assertFalse(assets)

    def test_reject_incomplete_or_failed_run(self):
        cell = dict(cell_type="code", source="lab3.scene()", metadata={"r17a_alt": "桌面"})
        for count, outputs in ((None, []), (1, []), (1, [{"output_type": "error"}])):
            with self.subTest(count=count, outputs=outputs), self.assertRaises(ValueError):
                render_lab(3, {"cells": [dict(cell, execution_count=count, outputs=outputs)]})

    def test_all_labs_match_saved_pages(self):
        for lab_id, cfg in LABS.items():
            with self.subTest(lab=lab_id):
                page, assets, transcript = render_lab(lab_id, json.loads(cfg["book"].read_bytes()))
                self.assertEqual(page.encode(), cfg["page"].read_bytes())
                self.assertNotIn("base64,", page)
                self.assertNotIn("../docs/", page)
                self.assertNotIn("<details>", page)
                for path, data in assets.items():
                    self.assertEqual(data, (cfg["page"].parent / path).read_bytes())
                if cfg["reference"] is not None and cfg["reference"].is_file():
                    self.assertEqual(transcript.encode(), cfg["reference"].read_bytes())
                if lab_id == 3:
                    self.assertEqual(sorted(p.suffix for p in assets), [".mp4"] + [".png"] * 3 + [".svg"] * 2)
                    for i, (path, _) in enumerate(assets.items(), 1):
                        if path.suffix == ".mp4":
                            self.assertRegex(
                                page,
                                rf'src="\./{re.escape(path.as_posix())}"[^>]*>.*?</video>\n</div>\n\n图 {i}　',
                            )
                        else:
                            self.assertRegex(
                                page, rf"!\[[^\n\]]+\]\(\./{re.escape(path.as_posix())}\)\n\n图 {i}　"
                            )
                    vision_fig = cfg["page"].parent / "figs/experiment-03/box_vision.png"
                    self.assertEqual(vision_fig.read_bytes(), (cfg["book"].parent / "recordings/box_vision.png").read_bytes())
                    self.assertRegex(page, r"!\[[^\n\]]+\]\(\./figs/experiment-03/box_vision\.png\)\n\n图 7　")
                if lab_id == 4:
                    self.assertEqual(sorted(p.suffix for p in assets), [".mp4"] + [".png"] * 3)
                    for static_name in ("triangulate.svg", "summary.svg", "vision_pair.png"):
                        fig_path = cfg["page"].parent / "figs/experiment-04" / static_name
                        self.assertEqual(fig_path.read_bytes(),
                                         (cfg["book"].parent / "recordings/lab4" / static_name).read_bytes())
                    for fname, fig_no in (("scene.png", 1), ("check_high.png", 2), ("triangulate.svg", 3),
                                          ("realign.mp4", 4), ("check_frozen.png", 5),
                                          ("summary.svg", 6), ("vision_pair.png", 7)):
                        if fname.endswith(".mp4"):
                            self.assertRegex(
                                page,
                                rf'src="\./figs/experiment-04/{re.escape(fname)}"[^>]*>.*?</video>\n</div>\n\n图 {fig_no}　',
                            )
                        else:
                            self.assertRegex(
                                page, rf"!\[[^\n\]]+\]\(\./figs/experiment-04/{re.escape(fname)}\)\n\n图 {fig_no}　"
                            )
                if lab_id == 5:
                    self.assertEqual(sorted(p.suffix for p in assets), [".mp4"] * 2 + [".png"] * 4 + [".svg"])
                    for static_name in ("state_card.svg", "hidden_card.svg",
                                        "vision_pair_still.png", "vision_pair_moved.png"):
                        fig_path = cfg["page"].parent / "figs/experiment-05" / static_name
                        self.assertEqual(fig_path.read_bytes(),
                                         (cfg["book"].parent / "recordings/lab5" / static_name).read_bytes())
                    for fname, fig_no in (("scene.png", 1), ("match_still.png", 2), ("state_card.svg", 3),
                                          ("transfer_still.mp4", 4), ("result_still.png", 5),
                                          ("desk_hidden.png", 6), ("hidden_card.svg", 7),
                                          ("disturb_moved.mp4", 8), ("summary.svg", 9),
                                          ("vision_pair_still.png", 10), ("vision_pair_moved.png", 11)):
                        if fname.endswith(".mp4"):
                            self.assertRegex(
                                page,
                                rf'src="\./figs/experiment-05/{re.escape(fname)}"[^>]*>.*?</video>\n</div>\n\n图 {fig_no}　',
                            )
                        else:
                            self.assertRegex(
                                page, rf"!\[[^\n\]]+\]\(\./figs/experiment-05/{re.escape(fname)}\)\n\n图 {fig_no}　"
                            )
                if lab_id == 6:
                    self.assertEqual(sorted(p.suffix for p in assets), [".mp4"] * 3 + [".png"] * 3 + [".svg"] * 4)
                    for fname, fig_no in (
                        ("scene.png", 1), ("serial_wait.mp4", 2), ("serial_timeline.svg", 3),
                        ("compare_timeline.svg", 4), ("stall_hold.mp4", 5), ("stall_compare.png", 6),
                        ("bump_slip.mp4", 7), ("bump_gap.svg", 8), ("result_bump.png", 9), ("summary.svg", 10),
                    ):
                        if fname.endswith(".mp4"):
                            self.assertRegex(
                                page,
                                rf'src="\./figs/experiment-06/{re.escape(fname)}"[^>]*>.*?</video>\n</div>\n\n图 {fig_no}　',
                            )
                        else:
                            self.assertRegex(
                                page, rf"!\[[^\n\]]+\]\(\./figs/experiment-06/{re.escape(fname)}\)\n\n图 {fig_no}　"
                            )
                if lab_id == 7:
                    self.assertEqual(sorted(p.suffix for p in assets), [".mp4"] * 2 + [".png"] * 2 + [".svg"] * 2)
                    for fname, fig_no in (
                        ("scene.png", 1), ("bump_recover.mp4", 2), ("stall_scene.png", 3),
                        ("admission_flow.svg", 4), ("reuse_blue.mp4", 5), ("summary.svg", 6),
                    ):
                        if fname.endswith(".mp4"):
                            self.assertRegex(
                                page,
                                rf'src="\./figs/experiment-07/{re.escape(fname)}"[^>]*>.*?</video>\n</div>\n\n图 {fig_no}　',
                            )
                        else:
                            self.assertRegex(
                                page, rf"!\[[^\n\]]+\]\(\./figs/experiment-07/{re.escape(fname)}\)\n\n图 {fig_no}　"
                            )


if __name__ == "__main__":
    unittest.main()
