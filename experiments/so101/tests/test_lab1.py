"""SO-101 实验 1（评分器与执行记录）自动化回归单测。

核验：
1. CLI、01.ipynb、导出草稿 Markdown text 块与 main.txt 四方逐字节一致（全程用临时目录）。
2. 主线非空终端输出行数严格落在 35–45 行预算内。
3. 全部 8 字符制表对照表在 CJK 字宽 1.50–2.00 下零漂移。
4. 正文零破折号、零分号、无未转换 <details>、媒体路径指向 figs/experiment-01。
5. 5 份视觉素材齐全、均 < 1 MB、与 Notebook 内嵌逐字节一致；SVG <style> 无双引号且无尾换行。
6. 全部离线选做（seed88、hold）与 pair.show("all") 离线可跑，且零污染 experiments/so101/sim/01/ 与组队学习独立配图。
"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SO101_DIR = Path(__file__).resolve().parents[1]
EXPERIMENTS = SO101_DIR.parent
REPO = EXPERIMENTS.parent
SIM_DIR = SO101_DIR / "sim"
for _p in (str(SIM_DIR), str(EXPERIMENTS), str(REPO), str(REPO / "scripts"), str(SO101_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import export_so101
from labs import lab1
from labs.common import tab_table_drift_errors

BOOK_01 = SO101_DIR / "01.ipynb"
ASSETS_01 = SO101_DIR / "recordings/lab1"
LEGACY_01 = SIM_DIR / "01"


def _extract_text_blocks(md_text):
    return "".join(
        body for kind, body in re.findall(r"```(\w*)\n(.*?)```", md_text, flags=re.S)
        if kind == "text"
    )


def _snapshot_tree(folder):
    if not folder.exists():
        return {}
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


class Lab1Tests(unittest.TestCase):
    def test_four_way_byte_parity_budget_and_prose_rules(self):
        before_01 = _snapshot_tree(LEGACY_01)

        cli = subprocess.run(
            [sys.executable, "-B", str(SO101_DIR), "lab1"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        )
        cli_out = cli.stdout

        with tempfile.TemporaryDirectory(prefix="so101-lab1-export-") as td:
            draft_dir = Path(td)
            draft_md = draft_dir / "experiment-01.md"
            draft_ref = draft_dir / "experiment-01-main.txt"

            subprocess.run(
                [sys.executable, str(REPO / "scripts/export_so101.py"), "1",
                 "--out-dir", str(draft_dir), "--write-reference"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                [sys.executable, str(REPO / "scripts/export_so101.py"), "1",
                 "--out-dir", str(draft_dir), "--check"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )

            page, _assets, nb_transcript = export_so101.render_lab(
                1, json.loads(BOOK_01.read_bytes()), page_path=draft_md
            )
            self.assertEqual(cli_out, nb_transcript, "CLI 输出与 01.ipynb 内嵌运行输出不一致")
            self.assertEqual(page.encode("utf-8"), draft_md.read_bytes())
            self.assertEqual(cli_out.encode("utf-8"), draft_ref.read_bytes())
            self.assertEqual(_extract_text_blocks(page), cli_out)

            # 主线输出行数预算：35–45 行
            line_count = len([line for line in cli_out.splitlines() if line.strip()])
            self.assertGreaterEqual(line_count, 35, f"主线输出 {line_count} 行低于 35 行")
            self.assertLessEqual(line_count, 45, f"主线输出 {line_count} 行超过 45 行上限")

            # 正文底线：0 破折号、0 分号、无未转换 <details>、零旧图路径
            prose = re.sub(r"```.*?```", "", page, flags=re.S)
            self.assertNotIn("——", prose)
            self.assertNotIn("；", prose)
            self.assertNotIn("<details>", page)
            self.assertNotIn("figs/so101/", page)

            # 8 字符制表位零漂移
            tab_blocks, cur = [], []
            for line in cli_out.splitlines():
                if "\t" in line:
                    cur.append(line)
                elif cur:
                    tab_blocks.append("\n".join(cur))
                    cur = []
            if cur:
                tab_blocks.append("\n".join(cur))
            self.assertEqual(len(tab_blocks), 4)
            for tbl in tab_blocks:
                self.assertEqual(tab_table_drift_errors(tbl), [], f"表格漂移：\n{tbl}")

        self.assertEqual(_snapshot_tree(LEGACY_01), before_01, "主线运行污染了 experiments/so101/sim/01/")

    def test_assets_complete_sized_svg_clean_and_captions(self):
        expected = (
            "scene.png",
            "finals_1_51.png",
            "grader_rules.svg",
            "seed51_replay.mp4",
            "seed51_contact.png",
        )
        with tempfile.TemporaryDirectory(prefix="so101-lab1-assets-") as td:
            draft_dir = Path(td)
            draft_md = draft_dir / "experiment-01.md"
            subprocess.run(
                [sys.executable, str(REPO / "scripts/export_so101.py"), "1",
                 "--out-dir", str(draft_dir), "--write-reference"],
                cwd=REPO,
                check=True,
                capture_output=True,
                text=True,
            )
            page, assets, _ = export_so101.render_lab(
                1, json.loads(BOOK_01.read_bytes()), page_path=draft_md
            )
            self.assertEqual(
                {p.as_posix() for p in assets},
                {f"figs/experiment-01/{name}" for name in expected},
            )
            for name in expected:
                src = ASSETS_01 / name
                self.assertTrue(src.is_file(), f"缺少源素材：{src}")
                self.assertLess(src.stat().st_size, 1_000_000, f"{name} 超过 1 MB")
                self.assertEqual(assets[Path(f"figs/experiment-01/{name}")], src.read_bytes())
                exported = draft_dir / f"figs/experiment-01/{name}"
                self.assertTrue(exported.is_file())
                self.assertEqual(exported.read_bytes(), src.read_bytes())

            # SVG <style> 无双引号、无尾换行、含 Dublin Core 作者署名元数据
            svg_raw = (ASSETS_01 / "grader_rules.svg").read_text(encoding="utf-8")
            self.assertFalse(svg_raw.endswith("\n"), "SVG 不应包含末尾换行")
            style_match = re.search(r"<style>(.*?)</style>", svg_raw, flags=re.S)
            self.assertIsNotNone(style_match)
            self.assertNotIn('"', style_match.group(1))
            self.assertIn("<dc:creator>Bo Kang</dc:creator>", svg_raw)
            self.assertIn("<dc:relation>https://bokang.io</dc:relation>", svg_raw)
            self.assertIn("<dc:rights>CC BY-NC-SA 4.0</dc:rights>", svg_raw)

            # 5 份视觉素材的图注/视频说明紧跟对应图片/视频（静态图 图 1–4，视频 视频 1）
            fig_no = 0
            vid_no = 0
            for name in expected:
                if name.endswith(".mp4"):
                    vid_no += 1
                    self.assertRegex(
                        page,
                        rf'src="\./figs/experiment-01/{re.escape(name)}"[^>]*>.*?</video>\n</div>\n\n视频 {vid_no}　',
                    )
                else:
                    fig_no += 1
                    self.assertRegex(
                        page,
                        rf"!\[[^\n\]]+\]\(\./figs/experiment-01/{re.escape(name)}\)\n\n图 {fig_no}　",
                    )

    def test_optionals_show_all_and_zero_pollution(self):
        before_01 = _snapshot_tree(LEGACY_01)
        tl_figs_root = REPO / "team-learning/01-harness-so101/figs"
        before_tl_figs = _snapshot_tree(tl_figs_root)

        # 1. 选做 1（种子 50–99 排查新失败回合）与选做 2（松手前结束）均本地可跑
        for sub, expected_snippets in (
            ("more", ("[51, 88]", "种子 88", "8.2", "失败：红色积木不在绿色积木上")),
            ("hold", ("只执行前 7 步", "失败：夹爪还碰着红色积木")),
        ):
            with self.subTest(optional=sub):
                r = subprocess.run(
                    [sys.executable, "-B", str(SO101_DIR), "lab1", sub],
                    cwd=REPO,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                for snippet in expected_snippets:
                    self.assertIn(snippet, r.stdout)

        # 2. pair.show("all") 返回 None 且可完整打印 10 个动作
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            with lab1.run(1, 51) as pair:
                res = pair.show("all")
        self.assertIsNone(res)
        out = buf.getvalue()
        self.assertIn("种子 1 完整执行记录（共 10 个动作", out)
        self.assertIn("种子 51 完整执行记录（共 10 个动作", out)

        # 3. 确认 experiments/so101/sim/01/ 与组队学习独立配图零污染
        self.assertEqual(_snapshot_tree(LEGACY_01), before_01, "选做运行污染了 experiments/so101/sim/01/")
        after_tl_figs = _snapshot_tree(tl_figs_root)
        if tl_figs_root.is_dir():
            self.assertEqual(len(after_tl_figs), 18, "team-learning/01-harness-so101/figs/ 配图数量应为 18 张")
            self.assertEqual(after_tl_figs, before_tl_figs, "运行污染了组队学习配图")

    def test_shallow_tmpdir_isolation_like_linux_tmp(self):
        """回归防线：模拟 Linux 浅层 TMPDIR=/tmp，确保 runner 隔离目录与 sim/01..07 不触发 parents[3] 越界。"""
        import os
        from labs.runner import run_legacy

        # 1. 在 TMPDIR=/tmp 下运行 smoke（复现 Linux /tmp 默认临时目录深度）
        env = os.environ.copy()
        env["TMPDIR"] = "/tmp"
        smoke = subprocess.run(
            [sys.executable, "-B", str(SO101_DIR), "smoke"],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(smoke.returncode, 0, f"TMPDIR=/tmp 下 smoke 失败：\n{smoke.stderr}\n{smoke.stdout}")

        # 2. 即使 workdir 位于 /tmp 顶层，run_legacy 镜像层级后 out_dir 深度仍足以容纳 parents[3]
        with tempfile.TemporaryDirectory(prefix="so101-shallow-", dir="/tmp") as td:
            with run_legacy("01", "run_with_record.py", ["1"], workdir=Path(td)) as r:
                self.assertTrue(r.record_path.is_file())
                iso_parent = r.out_dir.parent.parent
                self.assertGreaterEqual(len(iso_parent.resolve().parents), 4)

        # 3. 核查全部 sim/01..07/*.py 在浅层伪 __file__（仅 2 层，比 Linux /tmp 还浅）下绝不抛 IndexError
        saved_path = list(sys.path)
        try:
            for script in sorted(SIM_DIR.glob("0[1-7]/*.py")):
                src = script.read_text(encoding="utf-8")
                if "HERE.parents[3]" not in src:
                    continue
                self.assertIn("len(HERE.parents) > 3", src, f"{script.relative_to(REPO)} 存在未保护的 HERE.parents[3]")
                header = "\n".join(
                    line for line in src.splitlines()
                    if line.startswith(("import sys", "from pathlib ", "HERE = ", "sys.path[:0] = "))
                )
                ns = {"__file__": "/a/b/" + script.name}
                exec(compile(header, str(script), "exec"), ns)
        finally:
            sys.path[:] = saved_path


if __name__ == "__main__":
    unittest.main()
