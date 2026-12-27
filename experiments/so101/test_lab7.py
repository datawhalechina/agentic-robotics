"""SO-101 实验 7（技能与技能库）自动化回归单测。

核验：
1. CLI、07.ipynb、导出草稿 Markdown text 块与 main.txt 四方逐字节一致（全程用临时目录）。
2. 主线非空终端输出行数严格落在 65–75 行预算内。
3. 全部主线与离线选做 8 字符制表对照表在 CJK 字宽 1.50–2.00 下零漂移。
4. 正文零破折号、零分号、无未转换 <details>、不引用只读旧图目录 figs/experiment-07；
   折叠块内第 1 轮真实纯文本输入（462 字符）与 harness.decide.compose 实算逐字节一致。
5. 6 份视觉素材齐全、均 < 1 MB、与 Notebook 内嵌逐字节一致；3 份独立 SVG 语法合法、
   <style> 无双引号、无尾换行，且包含全部三条 Dublin Core 作者元数据标签；
   静图（图 1–4）与视频（视频 1–2）分介质图注紧跟对应素材。
6. 全部离线选做（catalog、rule、独立副本 check_full_demo 与无密钥 live 提示）离线可跑且返回 None，
   全程确保 experiments/skills/、experiments/07/ 与 54 张受保护旧图零改动（兼容双仓）。
"""
from contextlib import redirect_stdout
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

SO101_DIR = Path(__file__).resolve().parent
EXPERIMENTS = SO101_DIR.parent
REPO = EXPERIMENTS.parent
for _p in (str(EXPERIMENTS), str(EXPERIMENTS / "dev"), str(SO101_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import export_so101
from so101 import lab7
from so101.common import tab_table_drift_errors

BOOK_07 = SO101_DIR / "07.ipynb"
ASSETS_07 = SO101_DIR / "recordings/lab7"
LEGACY_07 = EXPERIMENTS / "07"
SKILLS_DIR = EXPERIMENTS / "skills"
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


class Lab7Tests(unittest.TestCase):
    def test_four_way_byte_parity_budget_and_prose_rules(self):
        before_07 = _snapshot_tree(LEGACY_07)
        before_skills = _snapshot_tree(SKILLS_DIR)

        cli = subprocess.run(
            [sys.executable, "-B", str(SO101_DIR), "lab7"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        )
        cli_out = cli.stdout

        with tempfile.TemporaryDirectory(prefix="so101-lab7-export-") as td:
            draft_dir = Path(td)
            draft_md = draft_dir / "experiment-07.md"
            draft_ref = draft_dir / "experiment-07-main.txt"

            subprocess.run(
                [sys.executable, str(EXPERIMENTS / "dev/export_so101.py"), "7",
                 "--out-dir", str(draft_dir), "--write-reference"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                [sys.executable, str(EXPERIMENTS / "dev/export_so101.py"), "7",
                 "--out-dir", str(draft_dir), "--check"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )

            page, _assets, nb_transcript = export_so101.render_lab(
                7, json.loads(BOOK_07.read_bytes()), page_path=draft_md
            )
            self.assertEqual(cli_out, nb_transcript, "CLI 输出与 07.ipynb 内嵌运行输出不一致")
            self.assertEqual(page.encode("utf-8"), draft_md.read_bytes())
            self.assertEqual(cli_out.encode("utf-8"), draft_ref.read_bytes())
            self.assertEqual(_extract_text_blocks(page), cli_out)

            # 主线非空输出行数预算：65–75 行
            line_count = len([line for line in cli_out.splitlines() if line.strip()])
            self.assertGreaterEqual(line_count, 65, f"主线输出 {line_count} 行低于 65 行")
            self.assertLessEqual(line_count, 75, f"主线输出 {line_count} 行超过 75 行上限")

            # 正文底线：0 破折号、0 分号、无未转换 <details>、不碰旧图目录、避开禁用词
            prose = re.sub(r"```.*?```", "", page, flags=re.S)
            self.assertNotIn("——", prose)
            self.assertNotIn("；", prose)
            self.assertNotIn("<details>", page)
            self.assertNotIn("figs/experiment-07", page)
            for forbidden in ("0 费用", "停稳", "红块", "绿块", "空爪", "原录"):
                self.assertNotIn(forbidden, prose, f"正文出现禁用词：{forbidden}")

            # 全部 8 字符制表对照表零漂移
            tab_blocks = _extract_tab_blocks(cli_out)
            self.assertEqual(len(tab_blocks), 7)
            for tbl in tab_blocks:
                self.assertEqual(tab_table_drift_errors(tbl), [], f"表格漂移：\n{tbl}")

            # 折叠块第 1 轮真实纯文本输入与 harness.decide.compose 实算逐字节一致
            t1_exact = lab7.turn1_prompt_text()
            self.assertEqual(len(t1_exact), 462)
            self.assertIn(f"```\n{t1_exact}\n```", page, "折叠块第 1 轮输入与实算不一致")

        self.assertEqual(_snapshot_tree(LEGACY_07), before_07, "主线运行污染了 experiments/07/")
        self.assertEqual(_snapshot_tree(SKILLS_DIR), before_skills, "主线运行污染了 experiments/skills/")

    def test_assets_complete_sized_svg_clean_and_captions(self):
        expected = (
            "skill_architecture.svg",
            "seed4_old_vs_skill.mp4",
            "heights_gate_boundary.svg",
            "seed19_scope_split.png",
            "admission_digest_flow.svg",
            "seed10_vs_seed15.mp4",
        )
        with tempfile.TemporaryDirectory(prefix="so101-lab7-assets-") as td:
            draft_dir = Path(td)
            draft_md = draft_dir / "experiment-07.md"
            subprocess.run(
                [sys.executable, str(EXPERIMENTS / "dev/export_so101.py"), "7",
                 "--out-dir", str(draft_dir), "--write-reference"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )
            page, assets, _ = export_so101.render_lab(
                7, json.loads(BOOK_07.read_bytes()), page_path=draft_md
            )
            self.assertEqual(
                {p.as_posix() for p in assets},
                {f"figs/so101/07/{name}" for name in expected},
            )
            for name in expected:
                src = ASSETS_07 / name
                self.assertTrue(src.is_file(), f"缺少源素材：{src}")
                self.assertLess(src.stat().st_size, 1_000_000, f"{name} 超过 1 MB")
                self.assertEqual(assets[Path(f"figs/so101/07/{name}")], src.read_bytes())
                exported = draft_dir / f"figs/so101/07/{name}"
                self.assertTrue(exported.is_file())
                self.assertEqual(exported.read_bytes(), src.read_bytes())

            # 独立 SVG：XML 合法、<style> 无双引号、无尾换行、含三条 Dublin Core 作者元数据
            for svg_name in ("skill_architecture.svg", "heights_gate_boundary.svg", "admission_digest_flow.svg"):
                with self.subTest(svg=svg_name):
                    svg_raw = (ASSETS_07 / svg_name).read_text(encoding="utf-8")
                    ET.fromstring(svg_raw)
                    self.assertFalse(svg_raw.endswith("\n"), f"{svg_name} 不应包含末尾换行")
                    style_match = re.search(r"<style>(.*?)</style>", svg_raw, flags=re.S)
                    self.assertIsNotNone(style_match)
                    self.assertNotIn('"', style_match.group(1))
                    self.assertIn("<dc:creator>Bo Kang</dc:creator>", svg_raw)
                    self.assertIn("<dc:relation>https://bokang.io</dc:relation>", svg_raw)
                    self.assertIn("<dc:rights>CC BY-NC-SA 4.0</dc:rights>", svg_raw)

            # 6 份视觉素材的分介质图注紧跟对应图片/视频（静态图 图 1–4，视频 视频 1–2）
            fig_no = 0
            vid_no = 0
            for name in expected:
                if name.endswith(".mp4"):
                    vid_no += 1
                    self.assertRegex(
                        page,
                        rf'src="\./figs/so101/07/{re.escape(name)}"[^>]*>.*?</video>\n</div>\n\n视频 {vid_no}　',
                    )
                else:
                    fig_no += 1
                    self.assertRegex(
                        page,
                        rf"!\[[^\n\]]+\]\(\./figs/so101/07/{re.escape(name)}\)\n\n图 {fig_no}　",
                    )

    def test_optionals_helpers_and_zero_pollution(self):
        before_07 = _snapshot_tree(LEGACY_07)
        before_skills = _snapshot_tree(SKILLS_DIR)
        legacy_figs_root = REPO / "docs/simulation/figs"
        before_legacy_figs = {
            rel: h
            for i in range(1, 8)
            for rel, h in _snapshot_tree(legacy_figs_root / f"experiment-0{i}").items()
        }

        # 1. CLI 离线选做（catalog、rule）均可离线运行且制表表零漂移
        for sub, expected_snippets in (
            ("catalog", ("check-by-image", "get_image", "462 字符", "1806 字符", "read_skill(place-block)")),
            ("rule", ("--rule empty", "achieved=None", "水平偏差 0.8 mm", "16 mm 种子 0（--rule empty）：成功")),
        ):
            with self.subTest(optional=sub):
                r = subprocess.run(
                    [sys.executable, "-B", str(SO101_DIR), "lab7", sub],
                    cwd=REPO,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                for snippet in expected_snippets:
                    self.assertIn(snippet, r.stdout)
                for tbl in _extract_tab_blocks(r.stdout):
                    self.assertEqual(tab_table_drift_errors(tbl), [], f"选做 {sub} 表格漂移：\n{tbl}")

        # 2. Notebook 交互接口均返回 None，含隔离副本实跑 check_full_demo 与无密钥 live_demo 提示
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertIsNone(lab7.skill_overview())
            self.assertIsNone(lab7.height_gate_overview())
            self.assertIsNone(lab7.check_full_demo(runs=1, seeds=1))
            with mock.patch.object(lab7, "_has_live_api_key", return_value=(False, "API_KEY", "demo-model")):
                self.assertIsNone(lab7.live_demo(8))

        out = buf.getvalue()
        self.assertIn("b4b629e62f29493a", out)
        self.assertIn("状态=verified", out)
        self.assertIn("未检测到 API 密钥", out)

        # 3. 严格断言 experiments/skills/、experiments/07/ 与 54 张受保护旧图零污染（兼容双仓）
        self.assertEqual(_snapshot_tree(SKILLS_DIR), before_skills, "选做运行污染了 experiments/skills/")
        self.assertEqual(_snapshot_tree(LEGACY_07), before_07, "选做运行污染了 experiments/07/")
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
