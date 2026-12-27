"""实验 3。默认在本地回放模型的决定，逐次执行真实的仿真工具。"""
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parents[1]
SIM = HERE / "sim"
CORE = HERE / "labs" / "core"
for _p in (str(SIM), str(SIM / "penlab"), str(HERE.parents[1]), str(HERE.parent), str(HERE), str(HERE / "labs"), str(CORE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from plan import Episode, LIMIT, TASKS, VISION_TASKS, recording, write
from plan_score import COLORS, evaluate

MODES = {"replay": "大模型决策回放", "live": "大模型在线决策", "manual": "手动调用"}
VISION_MODES = {"replay": "大模型看图决策回放", "live": "大模型看图在线决策", "manual": "手动调用"}


def model_seconds(turns):
    """Recorded request durations, independent of replay speed and simulation time."""
    return sum(turn["reply"]["seconds"] for turn in turns)


def model_tokens(turns):
    """Total prompt and completion tokens across recorded or live turns."""
    prompt_tok = sum(turn["reply"].get("usage", {}).get("prompt_tokens", 0) for turn in turns)
    completion_tok = sum(turn["reply"].get("usage", {}).get("completion_tokens", 0) for turn in turns)
    return prompt_tok, completion_tok


def picture(name):
    """Show the reference figures only in an IPython kernel."""
    ipython = sys.modules.get("IPython")
    if ipython and getattr(ipython.get_ipython(), "kernel", None):
        from IPython.display import display, Image, SVG, Video
        path = HERE/"recordings"/name
        if path.suffix == ".svg":
            figure = SVG(filename=str(path))
        elif path.suffix == ".mp4":
            figure = Video(filename=str(path), embed=True, mimetype="video/mp4",
                           html_attributes="controls playsinline width=520")
        else:
            figure = Image(filename=str(path))
        display(figure, metadata={"r17a": {"file": name}})
        return True


def invocation(index, call):
    name, args = call["name"], call["arguments"]
    if not name:
        return f"{index}  未收到单个工具调用"
    params = ""
    if name == "store" and isinstance(args, dict):
        params = ", ".join(f"{key}={value:.2f}" if key == "frame" and type(value) in (float, int)
                           else f"{key}={value}" for key in ("slot", "candidate", "frame")
                           if (value := args.get(key)) is not None)
    return f"{index}  {name}({params})"


def feedback(event):
    result = event["result"]
    if "refused" in result:
        return "拒绝，" + result["refused"]
    if "empty" in result:
        return f"空位 {result['empty']}，未看清 {result['unknown']}"
    if "pens" in result:
        pens = "，".join(f"{p['candidate']} {COLORS[p['color']]}" for p in result["pens"])
        return f"照片时间 {result['frame']:.2f} 秒，{pens or '未识别出笔'}"
    if "answer" in result:
        return f"{event['arguments']['question']} 用户回答“{result['answer']}”"
    if "end" in result:
        return event["arguments"]["report"]
    return result["status"]


class Task:
    def __init__(self, folder, key, episode):
        self.folder, self.key, self.episode = folder, key, episode
        self.blocks = {}
        self.script = None
        self.result = None

    def _advance(self, target, manual=None):
        ep = self.episode
        if target in self.blocks:
            lines = self.blocks[target]
            print("\n".join(lines))
        else:
            if ep.end or target <= len(ep.history):
                raise ValueError("这一段没有单独运行过。可重复查看原来的段落，或用 start 新建回合。")
            lines = []

            def emit(line):
                lines.append(line)
                print(line, flush=True)

            def announce(i, call):
                emit(invocation(i, call))

            def preview(i, est, has_image):
                tag = "，附带笔盒图" if has_image else ""
                print(f"   … 即将发起第 {i} 次在线请求（预计输入约 {est:,} tokens{tag}）", flush=True)

            if not ep.history:
                if ep.mode != "manual":
                    emit(ep.instruction)
                    self.script = Episode(self.folder/"script", ep.instruction, "code")
                    while not self.script.end:
                        self.script.step(lambda *_: None)
                    if self.script.end == "unsupported":
                        emit("3/script  unsupported，无法识别这条指令。")
                    else:
                        emit("3/script  " + " → ".join(e["name"] for e in self.script.history))
                label = "manual" if ep.mode == "manual" else ("vlm" if ep.vision else "llm")
                labels = VISION_MODES if ep.vision else MODES
                emit(f"3/{label:<6}  {labels[ep.mode]}")
            while not ep.end and len(ep.history) < target:
                try:
                    event = ep.step(announce, manual, preview=preview if ep.mode == "live" else None)
                except BaseException:
                    ep.stream.close()
                    if not ep.end:
                        ep.end = "error"
                        ep.save()
                    raise
                emit("   → " + feedback(event))
            if ep.end:
                emit(f"结束原因    {ep.end}")
                emit(f"决策次数    {len(ep.history)} / {LIMIT}")
                if ep.mode != "manual":
                    emit(f"等待模型    {model_seconds(ep.record['turns']):.2f} 秒")
                    prompt_tok, completion_tok = model_tokens(ep.record["turns"])
                    if prompt_tok or completion_tok:
                        emit(f"模型用量    输入 {prompt_tok:,} / 输出 {completion_tok:,} tokens（共 {prompt_tok + completion_tok:,}）")
            self.blocks[target] = lines
            (self.folder/"output.txt").write_text(
                "".join(line+"\n" for block in self.blocks.values() for line in block))
        if self.key == "keep" and ep.mode == "replay" and target in (3, 5):
            picture({3: "transfer.mp4", 5: "desk.png"}[target])
        if self.key == "vision" and ep.mode == "replay" and ep.end:
            picture("box_vision.png")

    def until(self, n):
        if self.episode.mode == "manual" or type(n) is not int or not 1 <= n <= LIMIT:
            raise ValueError(f"请在非手动模式下指定 1 至 {LIMIT} 的决策次数")
        self._advance(n)

    def run(self):
        if self.episode.mode == "manual":
            raise ValueError("手动模式请用 call 指定工具和参数")
        if self.episode.end and LIMIT not in self.blocks and self.blocks:
            self._advance(next(reversed(self.blocks)))
        else:
            self._advance(LIMIT)

    def call(self, name, **arguments):
        if self.episode.mode != "manual":
            raise ValueError("请用 mode='manual' 新建独立的手动回合")
        self._advance(len(self.episode.history)+1, dict(name=name, arguments=arguments))

    def score(self):
        ep = self.episode
        self.result = evaluate(ep.folder, self.key)
        write(self.folder/"score.json", self.result)
        placed = self.key not in ("space", "green")
        lines = ["笔      最终位置    曾被拿起" + ("    placed" if placed else "")]
        for row in self.result["rows"]:
            text = f"{COLORS[row['color']]}    {row['location']}"
            text += " " * (20-sum(1 if ord(c) < 128 else 2 for c in text))
            text += "是" if row["lifted"] else "否"
            if placed:
                text += "          " + (str(row["placed"]) if row["lifted"] or row["placed"] else "—")
            lines.append(text)
        if self.key == "space":
            lines.append(f"实际缺口    {self.result['deficit']}    汇报缺口    {self.result['answer'].get('missing', '未回答')}")
        if self.result["passed"] is False:
            lines.append("任务未通过核验，详见 score.json")
        text = "\n".join(lines)
        (self.folder/"score.txt").write_text(text+"\n")
        print(text)
        if self.key == "keep" and ep.mode == "replay" and self.result["passed"]:
            picture("result.png")


def start(text, *, mode="replay", wait=True, out=None, vision=False):
    if mode not in MODES:
        raise ValueError("请选择 replay、live 或 manual")
    pool = VISION_TASKS if vision else TASKS
    key = next((k for k, v in pool.items() if v == text), None)
    if mode == "replay" and not key:
        raise ValueError("未找到回放，请选用以下原句。\n"+"\n".join(pool.values()))
    if out is None:
        (HERE/"out").mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="lab3-", dir=HERE/"out"))
    else:
        folder = Path(out)
        folder.mkdir(parents=True)
    sub = "manual" if mode == "manual" else ("vlm" if vision else "llm")
    episode = Episode(folder/sub, text, mode, key, wait, vision=vision)
    return Task(folder, key, episode)


def scene():
    """Show the initial desk in a notebook, or print its image path in a terminal."""
    if not picture("scene.png"):
        print(HERE/"recordings/scene.png")


def review(task):
    """Show only what the decision maker saw between each release and the next store."""
    if not task.episode.end:
        raise ValueError("请先完成回合")
    active = False
    for i, event in enumerate(task.episode.history, 1):
        if event["name"] == "store":
            active = event["result"].get("status") == "released"
        if active:
            print(invocation(i, event), "→", feedback(event))


def compare(a, b):
    left, right = a.episode, b.episode
    if left.end != "finish" or right.end != "finish":
        raise ValueError("请先完成两个回合")
    if left.record["protocol"] != right.record["protocol"]:
        raise ValueError("两个回合的场景或工具不同")
    same = 0
    for x, y in zip(left.record["turns"], right.record["turns"]):
        if x["reply"]["calls"] != y["reply"]["calls"] or x["result"] != y["result"]:
            break
        same += 1
    print(f"开头有 {same} 次调用的参数和返回相同。")
    for ep in (left, right):
        print(ep.instruction)
        print(" → ".join(e["name"] or "拒绝" for e in ep.history))
    if (a.key, b.key) == ("keep", "space") and left.source and right.source:
        picture("compare.svg")


def timeline():
    for key in ("blue", "keep"):
        data = recording(key, TASKS[key])
        print(data["instruction"])
        for name, row in (("脚本", data["script"]), ("模型", data)):
            turns = row["turns"]
            wait = model_seconds(turns) if name == "模型" else 0
            elapsed = sum(t["times"][1]-t["times"][0] for t in turns)
            if name == "模型":
                p, c = model_tokens(turns)
                usage = f"模型用量 {p + c:,} tokens（输入 {p:,} / 输出 {c:,}）"
            else:
                usage = "模型用量 0 tokens"
            print(f"{name}    {row['end']}    仿真 {elapsed:.2f} 秒    等待模型 {wait:.2f} 秒    {usage}")
    picture("timeline.svg")


def run_lesson(key=None, out=None, wait=True):
    """CLI and Python use the same staged output and physical checks."""
    if key == "timeline":
        timeline()
        return
    jobs = {}
    for name in (key,) if key else ("keep", "space"):
        job = start(TASKS[name], wait=wait, out=out/name if out else None)
        if name == "keep":
            job.until(3)
            job.until(5)
        job.run()
        job.score()
        jobs[name] = job
    if not key:
        compare(jobs["keep"], jobs["space"])
        timeline()
    return int(any(not j.result["passed"] for j in jobs.values()))
