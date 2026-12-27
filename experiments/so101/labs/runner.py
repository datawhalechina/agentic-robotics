"""SO-101 隔离子进程执行器与按教学事件索引的只读渐进展示游标（Task）。

设计原则：
1. 绝不复制 01..07/ 教学流程，也不污染仓库内的 01..07/out/ 与 skills/*/records/。
2. 01..05 等硬编码 HERE/out 的脚本在临时目录隔离运行（显式注入 sys.path + 软链 recorded/ + 临时 __file__）。
3. 06/run.py、07/run.py 与公共 run.py 保留原文件路径，直接传 --out 到临时目录。
4. 永远使用 sys.executable（绝不调用 .resolve()），确保子进程沿用 .venv 虚拟环境。
5. 离线回放/代码运行一次落盘后，通过 Task 的只读游标按教学事件分段展示（until -> 先猜 -> run -> score）。
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

_SO101 = Path(__file__).resolve().parents[1]
for _p in (str(_SO101), str(_SO101 / "sim"), str(_SO101.parent), str(_SO101.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from labs.common import EXPERIMENTS, REPO, SCORE_HEADER, SIM_DIR, stage_skill_library


def _python():
    """返回当前解释器路径（保留虚拟环境软链，绝不 .resolve()）。"""
    return sys.executable


def _resolve_script_out(out_root, out_name=None):
    if out_name is not None:
        target = out_root / out_name
        if not target.exists():
            raise FileNotFoundError(f"未生成预期输出目录：{target}")
        return target
    if not out_root.is_dir():
        return out_root
    dirs = sorted(p for p in out_root.iterdir() if p.is_dir())
    if len(dirs) == 1:
        return dirs[0]
    return out_root


def run_legacy(folder, script="run.py", args=(), workdir=None, out_name=None,
               skills_mode=None, include_archived_skills=False):
    """在完全隔离的临时目录中运行 experiments/so101/sim/01..07/ 的原有脚本。

    参数：
    - folder: "01".."07"
    - script: 目标脚本名，默认 "run.py"
    - args: 传给脚本的命令行参数列表/元组
    - workdir: 可选外部工作目录（若为 None，自动创建并由返回的 RunResult 管理清理）
    - out_name: 当单次运行在 out/ 下生成多个目录时指定子目录名（如 run_bad_calls.py）
    - skills_mode: 仅对 07/run.py 生效；若为 "staged"，把白名单技能库复制到临时目录并注入 --skills <dir>
    - include_archived_skills: 配合 skills_mode="staged" 使用，是否附带归档验证记录
    """
    folder = str(folder)
    orig_dir = SIM_DIR / folder
    src_path = orig_dir / script
    if not src_path.is_file():
        raise FileNotFoundError(f"找不到既有脚本：{src_path}")

    owns_tmp = workdir is None
    tmp_obj = tempfile.TemporaryDirectory(prefix=f"so101-lab{folder}-") if owns_tmp else None
    base = Path(tmp_obj.name) if owns_tmp else Path(workdir)
    base.mkdir(parents=True, exist_ok=True)
    str_args = [str(a) for a in args]

    # 06/run.py 和 07/run.py 原生支持 --out，必须保留原 __file__（尤其 07/run.py 依赖 HERE.parent / "run.py"）
    if folder in ("06", "07") and script == "run.py":
        out_dir = base / (out_name or "run_out")
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd_args = list(str_args)
        # 解析相对 --record 路径，防止 cwd 变化时找不到
        if "--record" in cmd_args:
            idx = cmd_args.index("--record") + 1
            if idx < len(cmd_args) and not Path(cmd_args[idx]).is_absolute():
                candidate = orig_dir / cmd_args[idx]
                if candidate.is_file():
                    cmd_args[idx] = str(candidate)
        if skills_mode == "staged":
            staged_skills = stage_skill_library(base / "staged_skills", include_archived=include_archived_skills)
            if "--skills" in cmd_args:
                idx = cmd_args.index("--skills")
                if idx + 1 < len(cmd_args) and not cmd_args[idx + 1].startswith("-"):
                    cmd_args[idx + 1] = str(staged_skills)
                else:
                    cmd_args.insert(idx + 1, str(staged_skills))
            else:
                cmd_args += ["--skills", str(staged_skills)]
        if "--out" not in cmd_args:
            cmd_args += ["--out", str(out_dir)]
        else:
            out_dir = Path(cmd_args[cmd_args.index("--out") + 1])

        done = subprocess.run([_python(), "-B", str(src_path), *cmd_args], cwd=base, capture_output=True, text=True)
        if done.returncode != 0:
            if owns_tmp:
                tmp_obj.cleanup()
            raise RuntimeError(f"运行 {folder}/{script} 失败（code={done.returncode}）：\n{done.stderr}\n{done.stdout}")
        return RunResult(out_dir=out_dir, stdout=done.stdout, stderr=done.stderr,
                         root_dir=base, _tmp=tmp_obj)

    # 01..05 或不带 --out 的辅助脚本：在隔离目录镜像仓库层级（确保浅层 TMPDIR=/tmp 下 parents[3] 不越界）
    iso_dir = base / "experiments" / "so101" / "sim" / folder
    iso_dir.mkdir(parents=True, exist_ok=True)
    rec_src = orig_dir / "recorded"
    rec_dst = iso_dir / "recorded"
    if rec_src.is_dir() and not rec_dst.exists():
        rec_dst.symlink_to(rec_src)

    # 解析相对 --record 路径（如 ../04/recorded/seed-3.jsonl）
    cmd_args = list(str_args)
    if "--record" in cmd_args:
        idx = cmd_args.index("--record") + 1
        if idx < len(cmd_args) and not Path(cmd_args[idx]).is_absolute():
            candidate = (orig_dir / cmd_args[idx]).resolve()
            if candidate.is_file():
                cmd_args[idx] = str(candidate)
    if "--experience" in cmd_args:
        idx = cmd_args.index("--experience") + 1
        if idx < len(cmd_args) and not Path(cmd_args[idx]).is_absolute():
            candidate = (orig_dir / cmd_args[idx]).resolve()
            if candidate.is_file():
                cmd_args[idx] = str(candidate)

    fake_file = iso_dir / script
    bootstrap = (
        "import sys\n"
        f"sys.path[:0] = [{str(orig_dir)!r}, {str(SIM_DIR)!r}, {str(REPO)!r}]\n"
        f"sys.argv = [{str(fake_file)!r}, *{cmd_args!r}]\n"
        f"src = open({str(src_path)!r}, encoding='utf-8').read()\n"
        f"ns = {{'__name__': '__main__', '__file__': {str(fake_file)!r}}}\n"
        f"exec(compile(src, {str(src_path)!r}, 'exec'), ns)\n"
    )
    done = subprocess.run([_python(), "-B", "-c", bootstrap], cwd=iso_dir, capture_output=True, text=True)
    if done.returncode != 0:
        if owns_tmp:
            tmp_obj.cleanup()
        raise RuntimeError(f"隔离运行 {folder}/{script} 失败（code={done.returncode}）：\n{done.stderr}\n{done.stdout}")
    out_dir = _resolve_script_out(iso_dir / "out", out_name=out_name)
    return RunResult(out_dir=out_dir, stdout=done.stdout, stderr=done.stderr,
                     root_dir=base, _tmp=tmp_obj)


def run_common(args=(), workdir=None, out_name="common_out",
               skills_mode=None, include_archived_skills=False):
    """在隔离输出目录中运行公共入口 experiments/so101/sim/run.py。"""
    owns_tmp = workdir is None
    tmp_obj = tempfile.TemporaryDirectory(prefix="so101-common-") if owns_tmp else None
    base = Path(tmp_obj.name) if owns_tmp else Path(workdir)
    base.mkdir(parents=True, exist_ok=True)
    out_dir = base / out_name
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd_args = [str(a) for a in args]
    if skills_mode == "staged":
        staged_skills = stage_skill_library(base / "staged_skills", include_archived=include_archived_skills)
        if "--skills" in cmd_args:
            idx = cmd_args.index("--skills")
            if idx + 1 < len(cmd_args) and not cmd_args[idx + 1].startswith("-"):
                cmd_args[idx + 1] = str(staged_skills)
            else:
                cmd_args.insert(idx + 1, str(staged_skills))
        else:
            cmd_args += ["--skills", str(staged_skills)]
    if "--out" not in cmd_args:
        cmd_args += ["--out", str(out_dir)]
    else:
        out_dir = Path(cmd_args[cmd_args.index("--out") + 1])

    done = subprocess.run([_python(), "-B", str(SIM_DIR / "run.py"), *cmd_args],
                          cwd=SIM_DIR, capture_output=True, text=True)
    if done.returncode != 0:
        if owns_tmp:
            tmp_obj.cleanup()
        raise RuntimeError(f"运行公共 run.py 失败（code={done.returncode}）：\n{done.stderr}\n{done.stdout}")
    return RunResult(out_dir=out_dir, stdout=done.stdout, stderr=done.stderr,
                     root_dir=base, _tmp=tmp_obj)


def grade(task, out_dir):
    """调用独立评分器 experiments/so101/sim/grader/<task>.py 核验最终物理状态。"""
    grader = SIM_DIR / "grader" / f"{task}.py"
    if not grader.is_file():
        raise FileNotFoundError(f"找不到独立评分器：{grader}")
    done = subprocess.run([_python(), "-B", str(grader), str(out_dir)], cwd=SIM_DIR, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"独立评分器出错：{done.stderr}\n{done.stdout}")
    text = done.stdout.strip()
    passed = text.startswith("成功")
    return {
        "passed": passed,
        "text": text,
        "formatted": f"{SCORE_HEADER}\n  {text}",
    }


def parse_events(record_path):
    """将 record.jsonl 解析为按教学事件归组的只读事件列表，并保留原始记录与结束条目。

    归组规则：
    - 实验 1 的 action 行：每条动作作为 1 个教学事件（kind="action"）。
    - 实验 2–7 的主循环记录：
      * 每条顶层 tool_call（有 id，或实验 2 无 id 且无 within）归为 1 个教学事件（kind="call"），
        附带紧邻其前的 decision（若有）以及在它之后紧跟的技能内部子调用（within 非 confirm）。
      * 每条 confirm 记录归为独立教学事件（kind="confirm"），附带此前紧邻的 within="confirm" 定位调用，
        从而精准支持实验 4 种子 16 在首次驳回处暂停（until("first_confirm")）和实验 5 种子 3 的确认驳回。
    """
    raw = [json.loads(line) for line in Path(record_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    header = raw[0] if raw and raw[0].get("type") == "start" else {}
    events = []
    end_record = None
    pending_decision = None
    pending_confirm_calls = []

    for row in raw:
        rtype = row.get("type")
        if rtype == "start":
            continue
        if rtype == "action":
            events.append({
                "index": len(events) + 1,
                "kind": "action",
                "time": row.get("time", 0.0),
                "name": row.get("name"),
                "arguments": row.get("arguments"),
                "returned": row.get("returned"),
                "observation": row.get("observation"),
                "blocks": row.get("blocks"),
                "raw": row,
            })
        elif rtype == "decision":
            pending_decision = row
        elif rtype == "tool_call":
            within = row.get("within")
            if within == "confirm":
                pending_confirm_calls.append(row)
            elif within and events and events[-1]["kind"] == "call":
                # 技能内部子调用（如 within="place_on"）归并到外层技能调用
                events[-1]["subcalls"].append(row)
            else:
                events.append({
                    "index": len(events) + 1,
                    "kind": "call",
                    "call_id": row.get("id"),
                    "time": row.get("time", 0.0),
                    "name": row.get("name"),
                    "arguments": row.get("arguments") or {},
                    "result": row.get("result") or {},
                    "observation": row.get("observation"),
                    "state_changes": [],
                    "blocks": row.get("blocks"),
                    "decision": pending_decision,
                    "subcalls": [],
                    "raw": row,
                })
                pending_decision = None
        elif rtype == "state":
            if events and events[-1]["kind"] == "call":
                changed = row.get("changed")
                if isinstance(changed, list):
                    events[-1]["state_changes"].extend(changed)
                elif changed is not None:
                    events[-1]["state_changes"].append(changed)
        elif rtype == "confirm":
            events.append({
                "index": len(events) + 1,
                "kind": "confirm",
                "call_id": row.get("id"),
                "time": row.get("time", 0.0),
                "achieved": row.get("achieved"),
                "reason": row.get("reason", ""),
                "decision": pending_decision,
                "subcalls": list(pending_confirm_calls),
                "raw": row,
            })
            pending_decision = None
            pending_confirm_calls.clear()
        elif rtype in ("finish", "end"):
            end_record = row
            pending_decision = None

    return header, events, end_record, raw


class RunResult:
    """一次隔离运行的底层落盘结果，支持作为上下文管理器自动清理临时目录。"""

    def __init__(self, out_dir, stdout, stderr, root_dir, _tmp=None):
        self.out_dir = Path(out_dir)
        self.stdout = stdout
        self.stderr = stderr
        self.root_dir = Path(root_dir)
        self._tmp = _tmp

    @property
    def record_path(self):
        return self.out_dir / "record.jsonl"

    @property
    def final_state_path(self):
        return self.out_dir / "final_state.npy"

    def close(self):
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


class Task:
    """面向读者的只读渐进展示会话（一次真实运行落盘 + 按教学事件游标分步揭晓）。"""

    def __init__(self, run_result, task_name="stack", offline_note="本回合已真实跑完存盘，按步骤分段查看；改参数请另起新回合。"):
        self._run = run_result
        self.task_name = task_name
        self.offline_note = offline_note
        self.header, self.events, self.end, self.raw = parse_events(run_result.record_path)
        self.cursor = 0
        self._score_cache = None

    @property
    def out_dir(self):
        return self._run.out_dir

    @property
    def stdout(self):
        return self._run.stdout

    @property
    def finished(self):
        return self.cursor >= len(self.events)

    def _resolve_target(self, target):
        if isinstance(target, int):
            if target < 0 or target > len(self.events):
                raise ValueError(f"事件序号超出范围：{target}（共 {len(self.events)} 个教学事件）")
            return target
        if target == "first_confirm":
            for ev in self.events:
                if ev["kind"] == "confirm":
                    return ev["index"]
            raise ValueError("该回合记录中没有 confirm 事件")
        if target == "first_reject":
            for ev in self.events:
                if ev["kind"] == "call" and ev["result"].get("accepted") is False:
                    return ev["index"]
                if ev["kind"] == "confirm" and ev["achieved"] is False:
                    return ev["index"]
            raise ValueError("该回合记录中没有拒绝或驳回事件")
        if target == "first_miss":
            for ev in self.events:
                if ev["kind"] == "call" and (
                    ev["result"].get("reached") is False or ev["result"].get("achieved") is False
                ):
                    return ev["index"]
            raise ValueError("该回合记录中没有未到位或未达成事件")
        raise ValueError(f"不支持的暂停目标：{target!r}")

    def until(self, target):
        """将只读展示游标推进到指定事件编号或里程碑，返回本段新揭晓的事件列表。"""
        stop = self._resolve_target(target)
        if stop < self.cursor:
            raise ValueError(f"游标已过 {stop}（当前在 {self.cursor}），如需重看请调用 show('all') 或另起新回合")
        chunk = self.events[self.cursor:stop]
        self.cursor = stop
        return chunk

    def run(self):
        """将游标从当前位置续播到回合结束，返回剩余事件列表与结束记录。"""
        chunk = self.events[self.cursor:]
        self.cursor = len(self.events)
        return chunk, self.end

    def score(self):
        """调用独立评分器核验本回合最终物理状态（延迟揭晓并缓存）。"""
        if self._score_cache is None:
            self._score_cache = grade(self.task_name, self.out_dir)
        return self._score_cache

    def show(self, what="all"):
        """查看完整事件记录或结束状态。"""
        if what == "all":
            return list(self.events), self.end
        if what == "raw":
            return list(self.raw)
        if what == "end":
            return self.end
        raise ValueError(f"未知的 show 参数：{what!r}")

    def close(self):
        self._run.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
