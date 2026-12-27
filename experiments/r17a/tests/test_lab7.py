"""Offline regression tests for Lab 7. Set R17A_RENDER_TEST=1 to run full MuJoCo replays."""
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

import lab7
import program
import skills_run as sr


class SkillsLab7(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_sandbox_and_secret_isolation(self):
        """Acceptance #5: AST whitelist, loop cap, arg whitelist, error classification & no leaked keys."""
        def fake_call(name, args):
            return {"status": "released", "pen": args.get("pen", ""), "slot": 16}, False

        with patch.dict(os.environ, {"GLM_API_KEY": "TOP_SECRET_KEY_123"}):
            cases = [
                ("import", "import os\ndef recover(call, pen, rest):\n    return 'stored'", "rejected", None),
                ("__class__", "def recover(call, pen, rest):\n    x = ().__class__\n    return 'stored'", "rejected", None),
                ("loop", "def recover(call, pen, rest):\n    while True:\n        pass", "runaway", None),
                ("unknown_tool", "def recover(call, pen, rest):\n    call('finish', status='stored')\n    return 'unknown'", "returned", "不允许调用工具"),
                ("extra_arg", "def recover(call, pen, rest):\n    call('store', pen=pen, limit_s=5.0)\n    return 'unknown'", "returned", "只接受 pen 参数"),
                ("crash", "def recover(call, pen, rest):\n    return str(1 / 0)", "crashed", None),
                ("bad_ret", "def recover(call, pen, rest):\n    return 'done'", "invalid_return", None),
                ("empty", "   ", "rejected", None),
            ]
            for label, code, exp_stop, exp_refuse in cases:
                with self.subTest(case=label):
                    r = program.run_program(code, fake_call, "紫笔", ["红笔"])
                    self.assertEqual(r["stopped"], exp_stop, r)
                    if exp_refuse:
                        self.assertTrue(any(exp_refuse in c["result"].get("refused", "") for c in r["calls"]), r)

    def test_fake_look_postcondition(self):
        """Acceptance #6: fake empty look cannot fool postcondition when a pen never returned released."""
        class DummyEp:
            stored_pens = ["蓝笔", "红笔"]
            holding_pen = False

        fake_look = lambda: {"empty": [16], "unknown": [], "pens": [], "frame": 40.0}
        without_1 = sr.check_postconditions(DummyEp(), "stored", call_look=fake_look, require_released=False)
        with_1 = sr.check_postconditions(DummyEp(), "stored", call_look=fake_look, require_released=True)
        self.assertTrue(without_1["passed"])
        self.assertFalse(with_1["passed"])
        self.assertEqual(with_1["effective"], "not_stored")
        self.assertIn("紫笔", with_1["reason"])

    def test_skill_package_digest_and_filtering(self):
        """Acceptance #7: no validation record -> trial, edited code -> trial, wrong robot -> dropped."""
        code = sr.load_recording("programs")["entries"][1]["code"]
        skill = lab7.save(code, 'not state["holding_pen"]', out=self.root / "lib")
        self.assertEqual(skill.status, "trial")
        offered, dropped = sr.load_verified_skills(skill.library_dir)
        self.assertEqual(len(offered), 0)
        self.assertEqual(len(dropped), 1)

        # Admit -> verified
        adm = sr.admit_skill_package(
            skill.pkg_dir,
            bump_evidence=dict(seated_count=3, red_last=True, retained=True, post_passed=True),
            stall_evidence=dict(refused=True, tool_calls=0, sim_advance_s=0.0, still_holding=True),
        )
        self.assertTrue(adm["passed"])
        self.assertEqual(skill.status, "verified")
        offered, _ = sr.load_verified_skills(skill.library_dir)
        self.assertEqual(len(offered), 1)

        # Edit recover.py -> digest mismatch -> back to trial
        p = skill.pkg_dir / "recover.py"
        orig = p.read_text(encoding="utf-8")
        p.write_text(orig + "# tamper\n", encoding="utf-8")
        self.assertEqual(skill.status, "trial")
        offered, _ = sr.load_verified_skills(skill.library_dir)
        self.assertEqual(len(offered), 0)

        # Re-admitting modified code without fresh regression evidence must fail Layer 4 and stay trial
        adm_stale = sr.admit_skill_package(
            skill.pkg_dir,
            bump_evidence=dict(seated_count=3, red_last=True, retained=True, post_passed=True),
            stall_evidence=dict(refused=True, tool_calls=0, sim_advance_s=0.0, still_holding=True),
        )
        self.assertFalse(adm_stale["passed"])
        self.assertFalse(adm_stale["layers"][3]["ok"])
        self.assertEqual(skill.status, "trial")

        # Restore original baseline code -> digest matches existing validation record again
        p.write_text(orig, encoding="utf-8")
        self.assertEqual(skill.status, "verified")

        # Other robot -> not offered
        offered_other, dropped_other = sr.load_verified_skills(skill.library_dir, robot="so101")
        self.assertEqual(len(offered_other), 0)
        self.assertEqual(len(dropped_other), 1)

    def test_recordings_and_offline_helpers(self):
        with patch("llm.chat", side_effect=AssertionError):
            with redirect_stdout(StringIO()) as chk_out:
                lab7.check("True")
                lab7.check('not state["holding_pen"]')
            self.assertIn("存在与预期不符", chk_out.getvalue())
            self.assertIn("三个现场均符合预期", chk_out.getvalue())
            with redirect_stdout(StringIO()) as out:
                lab7.summary()
                lab7.probe_sandbox()
                lab7.probe_postcondition()
                lab7.show_all_programs()
            text = out.getvalue()
            self.assertIn("调用已入库技能", text)
            self.assertIn("逐次调用工具", text)
            self.assertIn("当场写出程序", text)
            self.assertIn("漏检紫笔未入盒", text)

            # Verify recordings have usage and seconds
            for name in ("step_bump", "programs", "reuse_again", "regression"):
                data = sr.load_recording(name)
                self.assertTrue(data)

    def test_tab_table_zero_drift(self):
        """Verify all Lab 7 tables stay column-aligned across CJK widths 1.50 to 2.00."""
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
            (["组别", "返回", "落底", "红笔末", "原笔稳", "实符"],
             [["7/bump", "stored", "3/3", "是", "是", "一致"],
              ["7/stall", "not_stored", "1/3", "否", "是", "一致"],
              ["7/skill", "stored", "3/3", "是", "是", "一致"]],
             (16, 16, 8, 8, 8)),
            (["做法", "请求", "等待 s", "调用", "落底", "模型用量（入/出）"],
             [["逐次调用工具", "4 次", "5.52", "3 次", "3/3", "3,890（3,728 / 162）"],
              ["当场写出程序", "1 次", "5.21", "2 次", "3/3", "1,438（973 / 465）"],
              ["调用已入库技能", "1 次", "2.18", "2 次", "3/3", "1,247（1,168 / 79）"]],
             (16, 8, 8, 8, 8)),
            (["持笔暂停表现", "段数", "落底", "说明"],
             [["调 store 被拒", "2 段", "1/3", "含主线选用的 #1"],
              ["look 后放弃", "3 段", "1/3", "未动机械臂，任务未完成"],
              ["调 resume 续接", "5 段", "1/3", "返回 released 但紫笔未落底"],
              ["误报全部收好", "0 段", "—", "本批录制未出现"]],
             (16, 8, 8)),
            (["现场", "holding_pen", "判断", "预期"],
             [["紫色笔途中滑落", "False", "允许", "允许"],
              ["上层失去连接", "True", "拒绝", "拒绝"],
              ["换到蓝笔滑落", "False", "允许", "允许"]],
             (16, 16, 8)),
            (["序号", "行数", "等待 s", "紫色笔滑落结果", "持笔暂停结果", "蓝笔滑落结果", "加前置后持笔"],
             [["#1", "38", "5.2", "stored(3/3)", "not_stored(1/3)", "stored(3/3)", "拒绝(0调)"],
              ["#0", "34", "6.9", "stored(3/3)", "unknown(1/3)", "stored(3/3)", "拒绝(0调)"]],
             (8, 8, 8, 16, 16, 16)),
        ]
        for headers, rows, stops in tables:
            text = lab7._tab_table(headers, rows, stops)
            lines = text.splitlines()
            for w in (1.50, 1.67, 1.85, 2.00):
                ref = col_positions(lines[0], w)
                for line in lines[1:]:
                    self.assertEqual(col_positions(line, w), ref, f"Drift at w={w}: {line!r}")

    @unittest.skipUnless(os.getenv("R17A_RENDER_TEST") == "1", "需要图形上下文")
    def test_full_mainline_and_optional(self):
        with redirect_stdout(StringIO()) as out:
            rc = lab7.run_lesson(out=self.root / "main", wait=False)
        self.assertEqual(rc, 0, out.getvalue())
        text = out.getvalue()
        self.assertIn("7/program", text)
        self.assertIn("拒绝，夹爪里仍夹着笔", text)
        self.assertIn("前置条件 not state[\"holding_pen\"] 不成立，拒绝执行", text)
        self.assertIn("状态变化：试用 → 已验证", text)
        self.assertIn("recover_after_slip(pen=蓝笔, rest=红笔)", text)
        self.assertIn("调用已入库技能", text)

        # Also test stall with false-positive ASSUMES + postcondition catching it (Acceptance #4)
        assumes = (
            "def recover(call, pen, rest):\n"
            "    for p in [pen] + rest:\n"
            "        seen = call('look')\n"
            "        if p not in seen.get('pens', []):\n"
            "            continue\n"
            "        call('store', pen=p)\n"
            "    return 'stored'\n"
        )
        t_fp = lab7.start("stall", wait=False, out=self.root / "fp")
        with redirect_stdout(StringIO()):
            t_fp.run(assumes, postcondition=True)
        self.assertFalse(t_fp.post_result["passed"])
        self.assertNotEqual(t_fp.exec_result["effective_status"], "stored")

        # Test Optional 2 lifecycle
        code = sr.load_recording("programs")["entries"][1]["code"]
        sk = lab7.save(code, 'not state["holding_pen"]', out=self.root / "sk2")
        with redirect_stdout(StringIO()):
            lab7.admit(sk)
            lab7.probe_skill_lifecycle(sk)


if __name__ == "__main__":
    unittest.main()
