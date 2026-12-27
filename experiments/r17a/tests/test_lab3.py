"""Offline regression tests. Set R17A_RENDER_TEST=1 to replay the five recordings."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import sys
_R17A = Path(__file__).resolve().parents[1]
for _p in (str(_R17A / 'sim'), str(_R17A / 'sim' / 'penlab'), str(_R17A.parents[1]), str(_R17A.parent), str(_R17A), str(_R17A / 'labs'), str(_R17A / 'labs' / 'core')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import lab3
from orchestration import by_code, prompt
from plan import Episode, LIMIT, TASKS, VISION_TASKS, recording
from plan_score import evaluate


def quiet(*args):
    pass


class Orchestration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_offline_default(self):
        with patch("harness.chat.chat", side_effect=AssertionError), \
                patch("llm.chat", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "未找到回放"):
                lab3.start("试试新说法", out=self.root/"unknown")
            with self.assertRaisesRegex(ValueError, "未找到回放"):
                lab3.start("试试新说法", vision=True, out=self.root/"unknown-v")
            with redirect_stdout(StringIO()):
                lab3.timeline()
            for name in ("keep", "space"):
                ep = Episode(self.root/name, TASKS[name], "code")
                ep.step(quiet)
                self.assertEqual(ep.end, "unsupported")
                self.assertEqual(ep.motions, 0)
                self.assertFalse(evaluate(ep.folder, name)["passed"])

    def test_prompt_and_recording(self):
        for key in TASKS:
            record = recording(key, TASKS[key])
            history = []
            for t in record["turns"]:
                messages, _ = prompt(TASKS[key], history)
                self.assertEqual(json.loads(messages[-1]["content"]),
                                 dict(instruction=TASKS[key], history=history))
                self.assertIn("usage", t["reply"])
                call, = t["reply"]["calls"]
                history.append(dict(**call, result=t["result"]))
            self.assertLessEqual(len(history), LIMIT)
            self.assertEqual(history[-1]["name"], "finish")
        for key, instr in VISION_TASKS.items():
            record = recording(key, instr, vision=True)
            self.assertLessEqual(len(record["turns"]), LIMIT)
            self.assertEqual(record["turns"][-1]["reply"]["calls"][0]["name"], "finish")
            self.assertTrue(all("usage" in t["reply"] for t in record["turns"]))

    def test_wait_summary(self):
        expected_rows = (
            ("keep", "10.95", "输入 6,211 / 输出 173 tokens（共 6,384）"),
            ("space", "4.72", "输入 2,050 / 输出 105 tokens（共 2,155）"),
        )
        for key, seconds, tokens in expected_rows:
            with self.subTest(key=key):
                task = lab3.start(TASKS[key], wait=False, out=self.root/key)
                ep = task.episode
                turns = ep.source["turns"]
                ep.tools.step["options"] = []
                with patch.object(ep, "execute", side_effect=[t["result"] for t in turns]), \
                        patch("plan.sleep") as sleep, redirect_stdout(StringIO()) as stdout:
                    if key == "keep":
                        task.until(3)
                        self.assertNotIn("等待模型", stdout.getvalue())
                        task.until(5)
                    task.run()
                sleep.assert_not_called()
                lines = stdout.getvalue().splitlines()
                self.assertEqual(lines[-3:], [f"决策次数    {len(turns)} / {LIMIT}",
                                             f"等待模型    {seconds} 秒",
                                             f"模型用量    {tokens}"])
                self.assertEqual(stdout.getvalue().count("等待模型"), 1)
                self.assertEqual((task.folder/"output.txt").read_text(), stdout.getvalue())
        with redirect_stdout(StringIO()) as stdout:
            lab3.timeline()
        for snippet in ("等待模型 4.38 秒", "等待模型 10.95 秒", "模型用量 2,858 tokens", "模型用量 6,384 tokens"):
            self.assertIn(snippet, stdout.getvalue())

    def test_manual_summary(self):
        task = lab3.start("手动结束", mode="manual", out=self.root/"manual")
        with redirect_stdout(StringIO()) as stdout:
            task.call("finish", report="结束", missing=0)
        self.assertIn("决策次数    1 / 12", stdout.getvalue())
        self.assertNotIn("等待模型", stdout.getvalue())
        self.assertNotIn("模型用量", stdout.getvalue())

    def test_three_pen_script(self):
        text = "按蓝、红、紫的顺序连续收笔。"
        history = [dict(name="look_box", result=dict(empty=[8, 16])),
                   dict(name="look_desk", result=dict(frame=1, pens=[dict(color="blue", candidate=0)]))]
        self.assertEqual(by_code(text, history)[0], "store")
        history.append(dict(name="store", result=dict(status="released")))
        self.assertEqual(by_code(text, history), ("look_box", {}))

    def test_budget_and_refusal(self):
        ep = Episode(self.root/"manual", "检查门控", "manual")
        for _ in range(LIMIT):
            event = ep.step(quiet, dict(name="store", arguments=dict(slot=8, candidate=0, frame=0)))
            self.assertEqual(event["result"], dict(refused="请先拍笔盒，再拍桌面"))
        self.assertEqual(ep.end, "budget")
        self.assertEqual(ep.motions, 0)
        with self.assertRaisesRegex(ValueError, "没有物理轨迹"):
            evaluate(ep.folder, None)
        with self.assertRaisesRegex(ValueError, "已结束"):
            ep.step(quiet)

    def test_wait_and_stop_on_mismatch(self):
        ep = Episode(self.root/"keep", TASKS["keep"], "replay", "keep")
        with patch("plan.sleep") as wait, patch.object(ep, "execute", return_value={"empty": []}):
            with self.assertRaisesRegex(ValueError, "第 1 次反馈不同"):
                ep.step(quiet)
            wait.assert_called_once_with(ep.source["turns"][0]["reply"]["seconds"])
        self.assertEqual(ep.end, "mismatch")
        self.assertEqual(len(ep.history), 1)

    def test_manual_ask(self):
        ep = Episode(self.root/"ask", "请帮忙", "manual")
        with patch("builtins.input", return_value="蓝笔"):
            event = ep.step(quiet, dict(name="ask", arguments={"question": "哪支笔？"}))
        self.assertEqual(event["result"], {"answer": "蓝笔"})
        self.assertEqual(ep.motions, 0)

    @unittest.skipUnless(os.getenv("R17A_RENDER_TEST") == "1", "需要图形上下文")
    def test_replays(self):
        for key, text in TASKS.items():
            task = lab3.start(text, wait=False, out=self.root/key)
            with redirect_stdout(StringIO()) as stdout:
                if key == "keep":
                    task.until(3)
                    first = stdout.getvalue()
                    task.until(5)
                    clock = task.episode.clock
                    with redirect_stdout(StringIO()) as again:
                        task.until(3)
                    self.assertEqual(first, again.getvalue())
                    self.assertEqual(clock, task.episode.clock)
                task.run()
                task.score()
            expected = sum(t["reply"]["seconds"] for t in task.episode.source["turns"])
            self.assertIn(f"等待模型    {expected:.2f} 秒\n", stdout.getvalue())
            self.assertTrue(task.result["passed"])
            self.assertEqual(task.episode.record["turns"], task.episode.source["turns"])
            if key == "blue":
                self.assertTrue(evaluate(task.script.folder, "blue")["passed"])
                with np.load(task.script.folder/"trace.npz") as a, np.load(task.episode.folder/"trace.npz") as b:
                    for part in ("pens", "arm"):
                        np.testing.assert_array_equal(a[part], b[part])
            if key == "space":
                # A pen lifted and put back in the same place must fail.
                path = task.episode.folder/"trace.npz"
                with np.load(path) as trace:
                    arm, pens = trace["arm"], trace["pens"]
                pens[20, 24, 2] += .04
                np.savez(path, arm=arm, pens=pens)
                self.assertFalse(evaluate(task.episode.folder, key)["passed"])
        for key, text in VISION_TASKS.items():
            task = lab3.start(text, wait=False, vision=True, out=self.root/key)
            with redirect_stdout(StringIO()) as stdout:
                task.run()
                task.score()
            self.assertTrue(task.result["passed"])
            self.assertIn("16 号位", stdout.getvalue())
            self.assertIn("模型用量", stdout.getvalue())

    @unittest.skipUnless(os.getenv("R17A_RENDER_TEST") == "1", "需要图形上下文")
    def test_stale(self):
        ep = Episode(self.root/"stale", TASKS["keep"], "manual")
        for t in recording("keep", TASKS["keep"])["turns"][:5]:
            ep.step(quiet, t["reply"]["calls"][0])
        before = ep.motions
        event = ep.step(quiet, dict(name="store", arguments=dict(slot=16, candidate=0, frame=5.5)))
        self.assertEqual(event["result"], dict(refused="照片已失效"))
        self.assertEqual(ep.motions, before)
        ep.step(quiet, dict(name="finish", arguments=dict(report="结束检查", missing=0)))


if __name__ == "__main__":
    unittest.main()
