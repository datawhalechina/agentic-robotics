"""SO-101 实验 3（编排）自动化回归单测。

核验：
1. CLI、03.ipynb、导出草稿 Markdown text 块与 main.txt 四方逐字节一致（全程用临时目录）。
2. 主线非空终端输出行数严格落在 55–65 行预算内。
3. 全部主线与离线选做 8 字符制表对照表在 CJK 字宽 1.50–2.00 下零漂移。
4. 正文零破折号、零分号、无未转换 <details>、不引用只读旧图目录 figs/experiment-03。
5. 6 份视觉素材齐全、均 < 1 MB、与 Notebook 内嵌逐字节一致；独立 SVG <style> 无双引号、
   无尾换行，且包含全部三条 Dublin Core 作者元数据标签。
6. 全部离线选做（limits、directions、thinking_tradeoff、show_input、无密钥时的 live 提示）
   离线可跑且返回 None，零污染 experiments/03/、robots/so101/ 与 54 张受保护旧图（兼容双仓）。
"""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

SO101_DIR = Path(__file__).resolve().parent
EXPERIMENTS = SO101_DIR.parent
REPO = EXPERIMENTS.parent
for _p in (str(EXPERIMENTS), str(EXPERIMENTS / "dev"), str(SO101_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import export_so101
from so101 import lab3
from so101.common import tab_table_drift_errors

BOOK_03 = SO101_DIR / "03.ipynb"
ASSETS_03 = SO101_DIR / "recordings/lab3"
LEGACY_03 = EXPERIMENTS / "03"
ROBOT_SO101 = EXPERIMENTS / "robots/so101/__init__.py"
PROTECTED_MANIFEST = EXPERIMENTS / "dev/baseline/so101/protected_figs.json"


def _extract_text_blocks(md_text):
    return "".join(
        body for kind, body in re.findall(r"```(\w*)\n(.*?)```", md_text, flags=re.S)
        if kind == "text"
    )


def _extract_tab_blocks(text):
    blocks, cur = [], []
    for line in text.splitlines():
        if "\t" in line:
            cur.append(line)
        elif cur:
            blocks.append("\n".join(cur))
            cur = []
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _snapshot_tree(folder):
    if not folder.exists():
        return {}
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


class Lab3Tests(unittest.TestCase):
    def test_four_way_byte_parity_budget_and_prose_rules(self):
        before_03 = _snapshot_tree(LEGACY_03)
        before_robot = hashlib.sha256(ROBOT_SO101.read_bytes()).hexdigest()

        cli = subprocess.run(
            [sys.executable, "-B", str(SO101_DIR), "lab3"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        )
        cli_out = cli.stdout

        with tempfile.TemporaryDirectory(prefix="so101-lab3-export-") as td:
            draft_dir = Path(td)
            draft_md = draft_dir / "experiment-03.md"
            draft_ref = draft_dir / "experiment-03-main.txt"

            subprocess.run(
                [sys.executable, str(EXPERIMENTS / "dev/export_so101.py"), "3",
                 "--out-dir", str(draft_dir), "--write-reference"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                [sys.executable, str(EXPERIMENTS / "dev/export_so101.py"), "3",
                 "--out-dir", str(draft_dir), "--check"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )

            page, _assets, nb_transcript = export_so101.render_lab(
                3, json.loads(BOOK_03.read_bytes()), page_path=draft_md
            )
            self.assertEqual(cli_out, nb_transcript, "CLI 输出与 03.ipynb 内嵌运行输出不一致")
            self.assertEqual(page.encode("utf-8"), draft_md.read_bytes())
            self.assertEqual(cli_out.encode("utf-8"), draft_ref.read_bytes())
            self.assertEqual(_extract_text_blocks(page), cli_out)

            # 主线输出行数预算：55–65 行
            line_count = len([line for line in cli_out.splitlines() if line.strip()])
            self.assertGreaterEqual(line_count, 55, f"主线输出 {line_count} 行低于 55 行")
            self.assertLessEqual(line_count, 65, f"主线输出 {line_count} 行超过 65 行上限")

            # 正文底线：0 破折号、0 分号、无未转换 <details>、零旧图路径
            prose = re.sub(r"```.*?```", "", page, flags=re.S)
            self.assertNotIn("——", prose)
            self.assertNotIn("；", prose)
            self.assertNotIn("<details>", page)
            self.assertNotIn("figs/experiment-03", page)

            # 8 字符制表位零漂移
            tab_blocks = _extract_tab_blocks(cli_out)
            self.assertEqual(len(tab_blocks), 7)
            for tbl in tab_blocks:
                self.assertEqual(tab_table_drift_errors(tbl), [], f"表格漂移：\n{tbl}")

        self.assertEqual(_snapshot_tree(LEGACY_03), before_03, "主线运行污染了 experiments/03/")
        self.assertEqual(
            hashlib.sha256(ROBOT_SO101.read_bytes()).hexdigest(),
            before_robot,
            "主线运行改动了 robots/so101/__init__.py",
        )

    def test_assets_complete_sized_svg_clean_and_captions(self):
        expected = (
            "orchestration_loop.svg",
            "seed51_code_recovery.mp4",
            "llm_turn_times.svg",
            "two_replays_carry.mp4",
            "carry_height_profile.svg",
            "seed594_descent_nudge.png",
        )
        with tempfile.TemporaryDirectory(prefix="so101-lab3-assets-") as td:
            draft_dir = Path(td)
            draft_md = draft_dir / "experiment-03.md"
            subprocess.run(
                [sys.executable, str(EXPERIMENTS / "dev/export_so101.py"), "3",
                 "--out-dir", str(draft_dir), "--write-reference"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )
            page, assets, _ = export_so101.render_lab(
                3, json.loads(BOOK_03.read_bytes()), page_path=draft_md
            )
            self.assertEqual(
                {p.as_posix() for p in assets},
                {f"figs/so101/03/{name}" for name in expected},
            )
            for name in expected:
                src = ASSETS_03 / name
                self.assertTrue(src.is_file(), f"缺少源素材：{src}")
                self.assertLess(src.stat().st_size, 1_000_000, f"{name} 超过 1 MB")
                self.assertEqual(assets[Path(f"figs/so101/03/{name}")], src.read_bytes())
                exported = draft_dir / f"figs/so101/03/{name}"
                self.assertTrue(exported.is_file())
                self.assertEqual(exported.read_bytes(), src.read_bytes())

            # 三张独立 SVG 均满足：<style> 无双引号、无尾换行、含三条 Dublin Core 作者元数据
            for svg_name in ("orchestration_loop.svg", "llm_turn_times.svg", "carry_height_profile.svg"):
                svg_raw = (ASSETS_03 / svg_name).read_text(encoding="utf-8")
                self.assertFalse(svg_raw.endswith("\n"), f"{svg_name} 不应包含末尾换行")
                style_match = re.search(r"<style>(.*?)</style>", svg_raw, flags=re.S)
                self.assertIsNotNone(style_match)
                self.assertNotIn('"', style_match.group(1))
                self.assertIn("<dc:creator>Bo Kang</dc:creator>", svg_raw)
                self.assertIn("<dc:relation>https://bokang.io</dc:relation>", svg_raw)
                self.assertIn("<dc:rights>CC BY-NC-SA 4.0</dc:rights>", svg_raw)

            # 6 份视觉素材的图注/视频说明紧跟对应图片/视频（静态图 图 1–4，视频 视频 1–2）
            fig_no = 0
            vid_no = 0
            for name in expected:
                if name.endswith(".mp4"):
                    vid_no += 1
                    self.assertRegex(
                        page,
                        rf'src="\./figs/so101/03/{re.escape(name)}"[^>]*>.*?</video>\n</div>\n\n视频 {vid_no}　',
                    )
                else:
                    fig_no += 1
                    self.assertRegex(
                        page,
                        rf"!\[[^\n\]]+\]\(\./figs/so101/03/{re.escape(name)}\)\n\n图 {fig_no}　",
                    )

    def test_optionals_helpers_and_zero_pollution(self):
        before_03 = _snapshot_tree(LEGACY_03)
        before_robot = hashlib.sha256(ROBOT_SO101.read_bytes()).hexdigest()
        legacy_figs_root = REPO / "docs/simulation/figs"
        before_legacy_figs = {
            rel: h
            for i in range(1, 8)
            for rel, h in _snapshot_tree(legacy_figs_root / f"experiment-0{i}").items()
        }

        # 1. CLI 离线选做 limits 与 directions 均离线可跑且制表表零漂移
        for sub, expected_snippets in (
            ("limits", ("max_turns=10", "budget", "6.22 s", "cancel_at=4", "cancelled", "4.56 s")),
            ("directions", ("give_up", "换了 1 个方向", "DeepSeek", "357.0", "19.8")),
        ):
            with self.subTest(optional=sub):
                r = subprocess.run(
                    [sys.executable, "-B", str(SO101_DIR), "lab3", sub],
                    cwd=REPO,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                for snippet in expected_snippets:
                    self.assertIn(snippet, r.stdout)
                for tbl in _extract_tab_blocks(r.stdout):
                    self.assertEqual(tab_table_drift_errors(tbl), [], f"选做 {sub} 表格漂移：\n{tbl}")

        # 2. Notebook 交互接口均返回 None，且 until("first_reject") 等价于 until(8)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertIsNone(lab3.show_input(1))
            self.assertIsNone(lab3.show_input(9))
            self.assertIsNone(lab3.thinking_tradeoff())

            llm = lab3.start("llm", 2)
            try:
                self.assertIsNone(llm.until("first_reject"))
                self.assertEqual(llm._task.cursor, 8)
                self.assertIsNone(llm.timing())
                self.assertIsNone(llm.show("all"))
            finally:
                llm.close()

            # 模拟无密钥环境验证 mode="live" 友好提示（绝不发起网络请求）
            with mock.patch.object(lab3, "_has_live_api_key", return_value=(False, "API_KEY", "demo-model")):
                self.assertIsNone(lab3.start("llm", 2, mode="live"))
                self.assertIsNone(lab3.run("llm", 2, mode="live").score())
                self.assertIsNone(lab3.live_demo(2))

        out = buf.getvalue()
        self.assertIn("3655 字符", out)
        self.assertIn("夹爪闭合时不能下降到 0.04 米以下", out)
        self.assertIn("不提供 until()", out)
        self.assertIn("未检测到 API 密钥", out)

        # 3. 确认 experiments/03/、robots/so101/__init__.py 与 54 张受保护旧图零污染
        self.assertEqual(_snapshot_tree(LEGACY_03), before_03, "选做运行污染了 experiments/03/")
        self.assertEqual(
            hashlib.sha256(ROBOT_SO101.read_bytes()).hexdigest(),
            before_robot,
            "选做运行改动了 robots/so101/__init__.py",
        )
        after_legacy_figs = {
            rel: h
            for i in range(1, 8)
            for rel, h in _snapshot_tree(legacy_figs_root / f"experiment-0{i}").items()
        }
        self.assertGreaterEqual(len(after_legacy_figs), 54, "docs/simulation/figs/experiment-01..07/ 旧图数量不足 54 张")
        self.assertEqual(after_legacy_figs, before_legacy_figs, "运行污染了原有实验旧图")
        if PROTECTED_MANIFEST.is_file():
            manifest = json.loads(PROTECTED_MANIFEST.read_text(encoding="utf-8"))
            for rel, meta in manifest["protected_figs"].items():
                fig = REPO / rel
                self.assertTrue(fig.is_file(), f"缺少受保护旧图：{rel}")
                self.assertEqual(hashlib.sha256(fig.read_bytes()).hexdigest(), meta["sha256"])


if __name__ == "__main__":
    unittest.main()
