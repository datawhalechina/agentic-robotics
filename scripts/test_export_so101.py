"""Offline unit tests for SO-101 notebook exporter (export_so101.py)."""
import base64
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_DEV = str(Path(__file__).resolve().parent)
if _DEV not in sys.path:
    sys.path.insert(0, _DEV)

from export_so101 import LABS, ROOT, convert_details, render_lab


class ExportSO101Tests(unittest.TestCase):
    def test_preserve_code_and_split_stream(self):
        chunks = ["   first ", "line\n\n", "   ```\n", "  last  \n\n"]
        cell = dict(
            cell_type="code",
            execution_count=1,
            metadata={},
            source=["if True:\n", "    print('x')\n\n"],
            outputs=[dict(output_type="stream", name="stdout", text=t) for t in chunks],
        )
        page, assets, transcript = render_lab(5, {"cells": [cell]})
        self.assertIn("```python\nif True:\n    print('x')\n\n```", page)
        self.assertEqual(transcript, "".join(chunks))
        self.assertIn(f"````text\n{transcript}````", page)
        self.assertFalse(assets)

    def test_convert_details_and_rewrite_links(self):
        md_cell = dict(
            cell_type="markdown",
            metadata={},
            source=[
                "请先看[实验准备](../../docs/simulation/so101/setup.md#环境配置与验证)，"
                "代码见[`grader/stack.py`](../../experiments/so101/sim/grader/stack.py)与[`harness/gate.py`](../../harness/gate.py)。\n\n",
                "<details>\n<summary>运行方式（无需密钥）</summary>\n\n离线直接跑。\n\n</details>\n",
            ],
        )
        page, _, _ = render_lab(1, {"cells": [md_cell]}, repo_url="")
        self.assertIn("[实验准备](setup.md#环境配置与验证)", page)
        self.assertIn("[`grader/stack.py`](../../../experiments/so101/sim/grader/stack.py)", page)
        self.assertIn("[`harness/gate.py`](../../../harness/gate.py)", page)
        self.assertIn("::: details 运行方式（无需密钥）\n离线直接跑。\n:::", page)
        self.assertNotIn("<details>", page)
        self.assertNotIn("../../docs/", page)

        # VitePress 站点模式：experiments/ 与 harness/ 相对链接转为仓库 blob/tree URL，避免构建报死链
        vp_page, _, _ = render_lab(1, {"cells": [md_cell]}, repo_url="https://example.com/org/repo")
        self.assertIn("[实验准备](setup.md#环境配置与验证)", vp_page)
        self.assertIn(
            "[`grader/stack.py`](https://example.com/org/repo/blob/main/experiments/so101/sim/grader/stack.py)",
            vp_page,
        )
        self.assertIn(
            "[`harness/gate.py`](https://example.com/org/repo/blob/main/harness/gate.py)",
            vp_page,
        )

        # 草稿输出路径下，docs、experiments 与 harness 链接必须同时按目标页目录重写且均真实可达
        with tempfile.TemporaryDirectory(prefix="so101-link-draft-") as td:
            draft_page = Path(td) / "sub" / "experiment-01.md"
            draft_md, _, _ = render_lab(1, {"cells": [md_cell]}, page_path=draft_page)
            targets = re.findall(r"\]\(([^)#]+)", draft_md)
            self.assertEqual(len(targets), 3)
            for t in targets:
                self.assertTrue((draft_page.parent / t).resolve().is_file(), f"草稿链接不可达：{t}")

    def test_assets_go_to_isolated_so101_figs_dir(self):
        png_bytes = b"\x89PNG\r\n\x1a\nfakepng"
        svg_text = "<svg xmlns='http://www.w3.org/2000/svg'></svg>"
        mp4_bytes = b"\x00\x00\x00\x18ftypmp42"
        cells = [
            dict(
                cell_type="code",
                execution_count=1,
                metadata={"so101_alt": "实验 5 桌面俯视图"},
                source=["lab5.scene()\n"],
                outputs=[dict(
                    output_type="display_data",
                    data={"image/png": base64.b64encode(png_bytes).decode()},
                    metadata={"so101": {"file": "scene.png"}},
                )],
            ),
            dict(
                cell_type="code",
                execution_count=2,
                metadata={"so101_alt": "警戒环示意图"},
                source=["lab5.diagram()\n"],
                outputs=[dict(
                    output_type="display_data",
                    data={"image/svg+xml": svg_text},
                    metadata={"so101": {"file": "ring.svg"}},
                )],
            ),
            dict(
                cell_type="code",
                execution_count=3,
                metadata={"so101_alt": "594 号对比回放"},
                source=["lab5.replay()\n"],
                outputs=[dict(
                    output_type="display_data",
                    data={"text/html": f'<video src="data:video/mp4;base64,{base64.b64encode(mp4_bytes).decode()}"></video>'},
                    metadata={"so101": {"file": "compare_594.mp4"}},
                )],
            ),
        ]
        page, assets, _ = render_lab(5, {"cells": cells})
        self.assertEqual(
            set(p.as_posix() for p in assets),
            {"figs/experiment-05/scene.png", "figs/experiment-05/ring.svg", "figs/experiment-05/compare_594.mp4"},
        )
        self.assertNotIn("figs/so101/", page)
        self.assertEqual(assets[Path("figs/experiment-05/scene.png")], png_bytes)
        self.assertEqual(assets[Path("figs/experiment-05/ring.svg")], svg_text.encode())
        self.assertEqual(assets[Path("figs/experiment-05/compare_594.mp4")], mp4_bytes)
        self.assertIn("![实验 5 桌面俯视图](./figs/experiment-05/scene.png)", page)
        self.assertIn('src="./figs/experiment-05/compare_594.mp4" aria-label="594 号对比回放"', page)

    def test_reject_incomplete_or_bad_output(self):
        cell = dict(cell_type="code", source="lab1.scene()", metadata={"so101_alt": "桌面"})
        for count, outputs in ((None, []), (1, []), (1, [{"output_type": "error"}])):
            with self.subTest(count=count, outputs=outputs), self.assertRaises(ValueError):
                render_lab(1, {"cells": [dict(cell, execution_count=count, outputs=outputs)]})

    def test_all_seven_labs_require_reference_files(self):
        self.assertEqual(sorted(LABS), [1, 2, 3, 4, 5, 6, 7])
        for lab_id, cfg in LABS.items():
            self.assertIsNotNone(cfg["reference"], f"Lab {lab_id} must declare a reference main.txt")
            self.assertEqual(cfg["page"], ROOT / f"docs/simulation/so101/experiment-0{lab_id}.md")
            self.assertEqual(cfg["figs_rel"].as_posix(), f"figs/experiment-0{lab_id}")

    def test_convert_details_standalone(self):
        raw = "<details>\n<summary>标题</summary>\n\n第一行\n第二行\n\n</details>"
        self.assertEqual(convert_details(raw), "::: details 标题\n第一行\n第二行\n:::")

    def test_cli_out_dir_draft_export_and_strict_check(self):
        nb = {
            "cells": [
                {
                    "cell_type": "code",
                    "execution_count": 1,
                    "metadata": {},
                    "source": ["print('ok')\n"],
                    "outputs": [{"output_type": "stream", "name": "stdout", "text": ["ok\n"]}],
                }
            ]
        }
        with tempfile.TemporaryDirectory(prefix="so101-export-cli-") as td:
            td = Path(td)
            draft_dir = td / "drafts"
            # 测试草稿导出和严格 --check（通过单测 stub book 路径，不污染仓库）
            fake_book = td / "05.ipynb"
            fake_book.write_text(json.dumps(nb), encoding="utf-8")
            script = (
                "import sys\n"
                f"sys.path.insert(0, {_DEV!r})\n"
                "import export_so101 as e\n"
                f"e.LABS[5]['book'] = e.Path({str(fake_book)!r})\n"
                "e.main()\n"
            )
            # 1. 仅导出草稿页（不写 main.txt）
            r1 = subprocess.run([sys.executable, "-c", script, "5", "--out-dir", str(draft_dir)],
                                capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertTrue((draft_dir / "experiment-05.md").is_file())

            # 2. 缺少 main.txt 时 --check 必须报错
            r2 = subprocess.run([sys.executable, "-c", script, "5", "--out-dir", str(draft_dir), "--check"],
                                capture_output=True, text=True)
            self.assertNotEqual(r2.returncode, 0)
            self.assertIn("缺少输出参考文件", r2.stderr)

            # 3. 补写 main.txt 后 --check 通过
            r3 = subprocess.run([sys.executable, "-c", script, "5", "--out-dir", str(draft_dir), "--write-reference"],
                                capture_output=True, text=True)
            self.assertEqual(r3.returncode, 0, r3.stderr)
            r4 = subprocess.run([sys.executable, "-c", script, "5", "--out-dir", str(draft_dir), "--check"],
                                capture_output=True, text=True)
            self.assertEqual(r4.returncode, 0, r4.stderr)


if __name__ == "__main__":
    unittest.main()
