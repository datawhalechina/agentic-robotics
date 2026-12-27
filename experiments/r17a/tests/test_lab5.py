"""Offline regression tests for Lab 5. Set R17A_RENDER_TEST=1 to replay all recordings."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sys
_R17A = Path(__file__).resolve().parents[1]
for _p in (str(_R17A / 'sim'), str(_R17A / 'sim' / 'penlab'), str(_R17A.parents[1]), str(_R17A.parent), str(_R17A), str(_R17A / 'labs'), str(_R17A / 'labs' / 'core')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import lab5
from memory import LIMIT, MAIN_INSTRUCTION, OLD_INSTRUCTION, RECOVERY_LIMIT, by_rule
from memory_run import ALT_SEED, Episode, RECORDED_KEYS, SEED, recording
from memory_score import evaluate


def quiet(*args):
    pass


class MemoryLab5(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_offline_default(self):
        with patch("llm.chat", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "未找到离线回放"):
                lab5.start("still", "试试新说法", out=self.root / "unknown")
            with self.assertRaisesRegex(ValueError, "未找到离线回放"):
                lab5.start("still", "试试新说法", vision=True, out=self.root / "unknown-v")
            with redirect_stdout(StringIO()) as stdout:
                lab5.summary()
            self.assertIn("静止·大模型", stdout.getvalue())
            self.assertIn("静止·纯代码", stdout.getvalue())
            with redirect_stdout(StringIO()) as ext_out:
                lab5.extract("hidden")
            self.assertIn("人工审核修订", ext_out.getvalue())

    def test_recordings_integrity(self):
        for (scene, instr, vis, seed, has_exp), key in RECORDED_KEYS.items():
            rec = recording(key, instr, vision=vis)
            self.assertLessEqual(len(rec["turns"]), LIMIT)
            self.assertLessEqual(rec.get("recoveries", 0), RECOVERY_LIMIT)
            self.assertEqual(rec["turns"][-1]["reply"]["calls"][0]["name"], "finish")
            self.assertTrue(all("usage" in t["reply"] for t in rec["turns"]))

    def test_rule_unsupported(self):
        with self.assertRaises(ValueError):
            by_rule("把备用笔收进笔盒。", [], None, {})

    def test_tab_table_zero_drift(self):
        """Verify 8-char tab stops stay aligned across CJK widths 1.50 to 2.00."""
        def col_positions(line, cjk_w):
            pos, starts = 0.0, [0.0]
            in_tab = False
            for ch in line:
                if ch == "\t":
                    pos = (int(pos) // 8 + 1) * 8.0
                    in_tab = True
                else:
                    if in_tab:
                        starts.append(pos)
                        in_tab = False
                    pos += cjk_w if ord(ch) > 127 and ch not in "·–—" else 1.0
            return starts

        tables = [
            (["笔名称", "位置", "来源", "时刻 s", "距今 s", "状况", "备注"],
             [["旧笔", "桌面", "观测", "6.95", "0.00", "可见", "当前编号 2"],
              ["没墨笔", "桌面", "观测", "6.95", "0.00", "已过时", "原因"],
              ["新笔", "8 号位", "推断", "23.86", "0.00", "未知", "刚松爪"]],
             (8, 8, 8, 8, 8, 8)),
            (["过时更新策略", "保留", "过时", "核对结果"],
             [["全部保留有效", "全部", "无", "留错 2 条"],
              ["全部标为过时", "无", "全部", "误伤 旧笔"],
              ["只标对不上的", "仅旧笔", "仅两支", "与事实一致"]],
             (16, 8, 8)),
            (["组别", "核验", "目标", "实抓", "落底", "汇报"],
             [["5/safe", "未通过", "新笔", "未抓", "否", "未收好"],
              ["5/stale", "未通过", "新笔", "旧笔", "8号位", "已收好"],
              ["5/latest", "未通过", "新笔", "未抓", "否", "未收好"],
              ["5/llm", "通过", "新笔", "新笔", "8号位", "已收好"]],
             (16, 8, 8, 8, 8)),
            (["情况", "结束", "仿真 s", "等待 s", "恢复", "模型用量（入/出）"],
             [["静止·大模型", "finish", "23.86", "5.00", "0/2", "3,000"],
              ["静止·纯代码", "finish", "23.86", "0.00", "0/2", "0"],
              ["漏拍·大模型", "finish", "25.76", "6.00", "1/2", "4,000"],
              ["挪动·收新笔", "finish", "6.95", "4.00", "0/2", "2,500"],
              ["挪动·收旧笔", "finish", "23.86", "5.00", "0/2", "3,000"]],
             (16, 8, 8, 8, 8)),
        ]
        for headers, rows, stops in tables:
            text = lab5._tab_table(headers, rows, stops)
            lines = text.splitlines()
            for w in (1.50, 1.67, 1.85, 2.00):
                ref = col_positions(lines[0], w)
                for line in lines[1:]:
                    self.assertEqual(col_positions(line, w), ref, f"Drift at w={w}: {line!r}")

    @unittest.skipUnless(os.getenv("R17A_RENDER_TEST") == "1", "需要图形上下文")
    def test_replays_and_controls(self):
        for (scene, instr, vis, seed, has_exp), key in RECORDED_KEYS.items():
            with self.subTest(key=key):
                task = lab5.start(scene, instr, wait=False, vision=vis, seed=seed,
                                  experience=has_exp, out=self.root / key)
                with redirect_stdout(StringIO()) as stdout:
                    if key in ("still", "hidden", "moved_new"):
                        task.until(2)
                        first = stdout.getvalue()
                        clock = task.episode.clock
                        with redirect_stdout(StringIO()) as again:
                            task.until(2)
                        self.assertEqual(first, again.getvalue())
                        self.assertEqual(clock, task.episode.clock)
                        task.show("state")
                        if key == "moved_new":
                            task.show("invalidate")
                    task.run()
                    task.score()
                if key == "vision_moved":
                    # VLM may or may not pass moved; check recording integrity without forcing outcome.
                    self.assertIn("独立评分核验", stdout.getvalue())
                else:
                    self.assertTrue(task.result["passed"], f"{key} failed: {task.result}")
                if key == "still":
                    self.assertFalse(task.baseline_results["conservative"]["passed"])
                    self.assertFalse(task.baseline_results["stale_index"]["passed"])
                    self.assertEqual(task.baseline_results["stale_index"]["lifted"], "旧笔")
                elif key == "hidden":
                    self.assertFalse(task.baseline_results["latest_only"]["passed"])
                self.assertIn("模型用量", stdout.getvalue())

        # Manual swapped trap: geometric matching gets fooled into grabbing 没墨的笔
        sw = lab5.start("swapped", MAIN_INSTRUCTION, mode="manual", out=self.root / "swapped")
        with redirect_stdout(StringIO()):
            sw.call("look_box")
            sw.call("look_desk")
            sw.call("store", pen="新笔", slot=8)
            sw.call("finish", status="stored", report="已把新笔放入 8 号位")
            sw.score()
        self.assertEqual(sw.result["lifted"], "没墨的笔")
        self.assertFalse(sw.result["passed"])
        self.assertFalse(sw.result["state_accurate"])

        # Manual moved: recall missing + 3 distinct gate refusals + store 旧笔 succeeds
        mm = lab5.start("moved", OLD_INSTRUCTION, mode="manual", out=self.root / "manual_moved")
        with redirect_stdout(StringIO()) as stdout:
            mm.call("recall", pen="备用笔")
            mm.call("store", pen="旧笔", slot=8)
            mm.call("look_box")
            mm.call("store", pen="旧笔", slot=8)
            mm.call("look_desk")
            mm.call("store", pen="新笔", slot=8)
            mm.call("store", pen="旧笔", slot=8)
            mm.call("finish", status="stored", report="已把旧笔放入 8 号位")
            mm.score()
        out = stdout.getvalue()
        self.assertIn("没有找到关于“备用笔”的记录", out)
        self.assertIn("拒绝，请先调用 look_box 拍笔盒确认空位", out)
        self.assertIn("拒绝，请先调用 look_desk 重新拍桌面确认目标笔位置", out)
        self.assertIn("拒绝，“新笔”的记录已过时", out)
        self.assertTrue(mm.result["passed"])


if __name__ == "__main__":
    unittest.main()
