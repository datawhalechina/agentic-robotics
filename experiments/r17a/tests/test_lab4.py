"""Offline regression tests for Lab 4. Set R17A_RENDER_TEST=1 to replay all recordings."""
from contextlib import redirect_stdout
from io import StringIO
import json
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

import lab4
from monitor import LIMIT, RECOVERY_LIMIT, by_rule, prompt
from monitor_run import (
    Episode, LOOK_ONLY_INSTRUCTION, MAIN_INSTRUCTION, RECORDED_KEYS, recording,
)
from monitor_score import evaluate


def quiet(*args):
    pass


class MonitoringLab4(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_offline_default(self):
        with patch("llm.chat", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "未找到离线回放"):
                lab4.start("high", "试试新说法", out=self.root / "unknown")
            with self.assertRaisesRegex(ValueError, "未找到离线回放"):
                lab4.start("high", "试试新说法", vision=True, out=self.root / "unknown-v")
            with redirect_stdout(StringIO()) as stdout:
                lab4.summary()
            self.assertIn("卡住·大模型", stdout.getvalue())
            self.assertIn("卡住·固定代码", stdout.getvalue())

    def test_recordings_integrity(self):
        for (scene, instr, vis), key in RECORDED_KEYS.items():
            rec = recording(key, instr, vision=vis)
            self.assertLessEqual(len(rec["turns"]), LIMIT)
            self.assertLessEqual(rec.get("recoveries", 0), RECOVERY_LIMIT)
            self.assertEqual(rec["turns"][-1]["reply"]["calls"][0]["name"], "finish")
            self.assertTrue(all("usage" in t["reply"] for t in rec["turns"]))
            if not vis:
                history = []
                for t in rec["turns"]:
                    messages, _ = prompt(instr, history)
                    self.assertEqual(json.loads(messages[-1]["content"]),
                                     dict(instruction=instr, history=history))
                    call, = t["reply"]["calls"]
                    history.append(dict(**call, result=t["result"]))

    def test_rule_unsupported(self):
        with self.assertRaises(ValueError):
            by_rule(LOOK_ONLY_INSTRUCTION, [])
        ep = Episode(self.root / "rule_unsup", "high", LOOK_ONLY_INSTRUCTION, "rule", wait=False)
        ep.step(quiet)
        self.assertEqual(ep.end, "unsupported")
        self.assertEqual(ep.motions, 0)
        self.assertFalse(evaluate(ep.folder)["passed"])

    def test_budget_and_refusal(self):
        ep = Episode(self.root / "budget", "high", "检查门控", "manual")
        for _ in range(LIMIT):
            event = ep.step(quiet, dict(name="realign", arguments=dict(frame=0)))
            self.assertEqual(event["result"], dict(refused="请先调用 check 检查笔帽位置"))
        self.assertEqual(ep.end, "budget")
        self.assertEqual(ep.motions, 0)
        with self.assertRaisesRegex(ValueError, "已结束"):
            ep.step(quiet)

    def test_manual_ask(self):
        ep = Episode(self.root / "ask", "high", "请帮忙", "manual")
        with patch("builtins.input", return_value="先不要重新对齐"):
            event = ep.step(quiet, dict(name="ask", arguments={"question": "需要重新对齐吗？"}))
        self.assertEqual(event["result"], {"answer": "先不要重新对齐"})
        self.assertEqual(ep.motions, 0)

    def test_wait_and_stop_on_mismatch(self):
        ep = Episode(self.root / "mismatch", "high", MAIN_INSTRUCTION, "replay", key="high")
        with patch("monitor_run.sleep") as wait, \
                patch.object(ep, "_run_generator", return_value={"verdict": "unknown"}):
            with self.assertRaisesRegex(ValueError, "第 1 次反馈不同"):
                ep.step(quiet)
            wait.assert_called_once_with(ep.source["turns"][0]["reply"]["seconds"])
        self.assertEqual(ep.end, "mismatch")
        self.assertEqual(len(ep.history), 1)

    def test_wait_summary(self):
        expected_rows = (
            ("high", "5.87", "输入 3,029 / 输出 100 tokens（共 3,129）"),
            ("normal", "3.89", "输入 1,433 / 输出 98 tokens（共 1,531）"),
            ("frozen", "6.17", "输入 2,249 / 输出 182 tokens（共 2,431）"),
        )
        for key, seconds, tokens in expected_rows:
            with self.subTest(key=key):
                task = lab4.start(key, wait=False, out=self.root / key)
                ep = task.episode
                turns = ep.source["turns"]
                with patch.object(ep, "_run_generator", side_effect=[t["result"] for t in turns]), \
                        patch("monitor_run.sleep") as sleep, redirect_stdout(StringIO()) as stdout:
                    if key == "high":
                        task.until(1)
                        self.assertNotIn("等待模型", stdout.getvalue())
                        task.until(2)
                    elif key == "frozen":
                        task.until(1)
                    task.run()
                sleep.assert_not_called()
                lines = stdout.getvalue().splitlines()
                self.assertEqual(lines[-2:], [f"等待模型    {seconds} 秒", f"模型用量    {tokens}"])
                self.assertEqual(stdout.getvalue().count("等待模型"), 1)
                self.assertEqual((task.folder / "output.txt").read_text(encoding="utf-8"), stdout.getvalue())

    def test_manual_refusals_without_motion(self):
        task = lab4.start("high", mode="manual", out=self.root / "manual0")
        with redirect_stdout(StringIO()) as stdout:
            task.call("realign", frame=0)
            task.call("finish", status="placed", report="没检查就报放好")
            task.call("finish", status="unknown", report="无法确认")
        out = stdout.getvalue()
        self.assertIn("拒绝，请先调用 check 检查笔帽位置", out)
        self.assertIn("拒绝，缺少最近一次动作后的正常高度检查记录", out)
        self.assertIn("决策次数    3 / 12", out)
        self.assertNotIn("等待模型", out)

    @unittest.skipUnless(os.getenv("R17A_RENDER_TEST") == "1", "需要图形上下文")
    def test_replays_and_controls(self):
        for (scene, instr, vis), key in RECORDED_KEYS.items():
            with self.subTest(key=key):
                task = lab4.start(scene, instr, wait=False, vision=vis, out=self.root / key)
                with redirect_stdout(StringIO()) as stdout:
                    if key == "high":
                        task.until(1)
                        first = stdout.getvalue()
                        clock = task.episode.clock
                        with redirect_stdout(StringIO()) as again:
                            task.until(1)
                        self.assertEqual(first, again.getvalue())
                        self.assertEqual(clock, task.episode.clock)
                        task.until(2)
                        task.show("realign")
                        with redirect_stdout(StringIO()) as full:
                            task.show("all")
                        self.assertIn("rotate5", full.getvalue())
                    elif key == "frozen":
                        task.until(1)
                    task.run()
                    task.score()
                self.assertTrue(task.result["passed"])
                if key in ("high", "frozen"):
                    self.assertFalse(task.nocheck_result["passed"])
                elif key == "normal":
                    self.assertTrue(task.nocheck_result["passed"])
                self.assertIn("模型用量", stdout.getvalue())

        w = lab4.start("high", mode="wait", wait=False, out=self.root / "wait_ctrl")
        with redirect_stdout(StringIO()):
            w.run()
            w.score()
        self.assertTrue(w.result["passed"])
        self.assertFalse(w.result["final"])

        r904 = lab4.start("high", mode="rule", seed=904, wait=False, out=self.root / "rule904")
        with redirect_stdout(StringIO()):
            r904.run()
            r904.score()
        self.assertTrue(r904.result["passed"])

        m = lab4.start("high", mode="manual", out=self.root / "manual3")
        with redirect_stdout(StringIO()) as stdout:
            m.call("realign", frame=0)
            m.call("check")
            f1 = m.episode.history[-1]["result"]["frame"]
            m.call("realign", frame=f1)
            m.call("realign", frame=f1)
            m.call("check")
            m.call("check")
            m.call("check")
            m.call("finish", status="placed", report="结束检查")
            m.score()
        out = stdout.getvalue()
        self.assertIn("拒绝，请先调用 check 检查笔帽位置", out)
        self.assertIn("拒绝，检查记录已过时，请先重新检查", out)
        self.assertIn(f"拒绝，已用完 {RECOVERY_LIMIT} 次恢复上限", out)


if __name__ == "__main__":
    unittest.main()
