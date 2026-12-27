"""Offline regression tests for Lab 6. Set R17A_RENDER_TEST=1 to replay all recordings."""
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

import lab6
from layered import LIMIT, MAIN_INSTRUCTION, RECOVERY_LIMIT
from layered_run import RECORDED_KEYS, recording


class LayeredLab6(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_offline_default(self):
        with patch("llm.chat", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "未找到离线回放"):
                lab6.start("serial", "试试新说法", out=self.root / "unknown")
            with self.assertRaisesRegex(ValueError, "未找到离线回放"):
                lab6.start("overlap", "试试新说法", vision=True, out=self.root / "unknown-v")
            with redirect_stdout(StringIO()) as stdout:
                lab6.summary()
            out = stdout.getvalue()
            self.assertIn("放好后·大模型", out)
            self.assertIn("抬起后·大模型", out)
            self.assertIn("固定代码程序", out)
            with redirect_stdout(StringIO()) as sw_out:
                lab6.delay_sweep()
            self.assertIn("11.46", sw_out.getvalue())

    def test_recordings_integrity(self):
        for (scene, instr, vis), key in RECORDED_KEYS.items():
            rec = recording(key, instr, vision=vis)
            self.assertLessEqual(len(rec["turns"]), LIMIT)
            self.assertLessEqual(rec.get("recoveries", 0), RECOVERY_LIMIT)
            self.assertEqual(rec["turns"][-1]["reply"]["calls"][0]["name"], "finish")
            for r in rec.get("llm_replies", []):
                self.assertIn("usage", r)
                self.assertIn("seconds", r)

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
            (["做法", "紫笔的去向"],
             [["不设有效期继续", "继续放完，进入 16 号位"],
              ["到期保持并夹紧", "到期 2 秒后仍在夹爪里"],
              ["改写为实测位置", "到期 2 秒后已掉落桌面"]],
             (16,)),
            (["检查", "汇报", "落底", "红笔末", "核验"],
             [["关闭", "已收好", "2/3", "否", "未通过"],
              ["启用", "已收好", "3/3", "是", "通过"]],
             (8, 8, 8, 8)),
            (["组别", "核验", "落底", "红笔末", "原笔稳", "汇报"],
             [["6/stall", "通过", "3/3", "是", "是", "已收好"]],
             (16, 8, 8, 8, 8)),
            (["方式", "笔间等", "原地等待 s", "仿真总时 s", "核验"],
             [["放好后", "2 次", "5.45", "72.68", "通过"],
              ["抬起后", "0 次", "2.33", "69.56", "通过"]],
             (8, 8, 16, 16)),
            (["情况", "仿真 s", "原地等待 s", "作废", "恢复", "模型用量（入/出）"],
             [["放好后·大模型", "72.68", "5.45", "0", "0/2", "4,289（4,193 / 96）"],
              ["抬起后·大模型", "69.56", "2.33", "0", "0/2", "4,283（4,206 / 77）"],
              ["固定代码程序", "67.23", "0.00", "0", "0/2", "0"],
              ["停顿·大模型", "82.33", "6.00", "1", "1/2", "8,072（7,834 / 238）"],
              ["被碰·大模型", "90.87", "5.41", "1", "1/2", "8,016（7,734 / 282）"]],
             (16, 8, 16, 8, 8)),
            (["延迟 s", "放好后等待 s", "抬起后等待 s", "每步请求等 s", "省时 s"],
             [["0", "0.00", "0.00", "0.00", "0.00"],
              ["20", "80.00", "57.08", "200.00", "22.92"]],
             (8, 16, 16, 16)),
        ]
        for headers, rows, stops in tables:
            text = lab6._tab_table(headers, rows, stops)
            lines = text.splitlines()
            for w in (1.50, 1.67, 1.85, 2.00):
                ref = col_positions(lines[0], w)
                for line in lines[1:]:
                    self.assertEqual(col_positions(line, w), ref, f"Drift at w={w}: {line!r}")

    @unittest.skipUnless(os.getenv("R17A_RENDER_TEST") == "1", "需要图形上下文")
    def test_replays_and_controls(self):
        tasks = {}
        for (scene, instr, vis), key in RECORDED_KEYS.items():
            with self.subTest(key=key):
                task = lab6.start(scene, instr, wait=False, vision=vis, out=self.root / key)
                with redirect_stdout(StringIO()) as stdout:
                    if key == "serial":
                        task.until(1)
                        first = stdout.getvalue()
                        clock = task.episode.clock
                        with redirect_stdout(StringIO()) as again:
                            task.until(1)
                        self.assertEqual(first, again.getvalue())
                        self.assertEqual(clock, task.episode.clock)
                        task.timeline()
                    elif key == "stall":
                        task.until(2)
                        task.show("report")
                        task.show("hold")
                    elif key == "bump":
                        task.until(2)
                        task.show("report")
                    task.run()
                    if key == "bump":
                        task.show("unchecked")
                    task.score()
                self.assertTrue(task.result["passed"], f"{key} failed: {task.result}")
                self.assertTrue(task.result["continuous"])
                tasks[key] = task

        # Compare serial vs overlap
        with redirect_stdout(StringIO()) as cmp_out:
            lab6.compare(tasks["serial"], tasks["overlap"])
            tasks["overlap"].show("contract")
            tasks["overlap"].show("gate")
        self.assertIn("0 次", cmp_out.getvalue())
        self.assertIn("3/3 支笔落底", cmp_out.getvalue())
        self.assertIn("照片已失效", cmp_out.getvalue())
        self.assertEqual(sum(w["changing_samples"] for w in tasks["serial"].result["wait_windows"]), 0)
        self.assertGreater(sum(w["changing_samples"] for w in tasks["overlap"].result["wait_windows"]), 0)

        # Verify stall hold comparison & bump unchecked failure
        hold_map = {r["tag"]: r for r in tasks["stall"].episode.hold_comparison}
        self.assertGreater(hold_map["6/hold"]["pen_z_mm"], 150.0)
        self.assertLess(hold_map["6/qpos"]["pen_z_mm"], 20.0)
        self.assertFalse(tasks["bump"].unchecked_result["passed"])
        self.assertEqual(tasks["bump"].unchecked_result["seated_count"], 2)

        # Manual mode: stop_at='turn', stop_at='release', limit_s=10.0 & 3 gate refusals
        mm = lab6.start("serial", mode="manual", out=self.root / "manual")
        with redirect_stdout(StringIO()) as stdout:
            mm.call("resume")
            mm.call("store", pen="蓝笔", stop_at="turn")
            mm.show("report")
            mm.call("store", pen="紫笔")
            mm.call("resume")
            mm.call("look")
            mm.call("resume")
            mm.call("store", pen="紫笔", limit_s=10.0)
            mm.show("report")
            mm.call("look")
            mm.call("resume")
            mm.call("store", pen="红笔", stop_at="release")
            mm.call("finish", status="stored", report="手动测试完成")
            mm.score()
        out = stdout.getvalue()
        self.assertIn("夹爪是空的", out)
        self.assertIn("夹爪里仍夹着笔", out)
        self.assertIn("尚未重新核对现场", out)
        self.assertIn("执行上限到期", out)
        self.assertIn("松爪动作一旦开始不可中途打断", out)
        self.assertEqual(mm.result["seated_count"], 3)
        self.assertTrue(mm.result["passed"], f"manual failed: {mm.result}")


if __name__ == "__main__":
    unittest.main()
