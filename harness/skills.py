"""技能：从技能库里读入技能包，按清单筛选，把提供的各条技能交给做决定的一方。

一条技能是技能库下面的一个文件夹，称为技能包。里面有说明文件 SKILL.md，开头是名称 name 和描述 description，
后面是正文；有清单 manifest.json；有验证记录的目录 records/；可执行技能另有代码。
这个文件在循环的旁边，循环不改。它做四件事：
1. 读入和筛选（load）。适用的机器人不是这一台、依赖的工具这台机器人没有、这个版本在这台机器人上不是已验证，都不提供。
2. 技能目录。提供的各条技能的名称和描述放进输入的 skills 一项，由 selecting 包在 select 的外面完成。
3. 读入正文的工具 read_skill。读过的正文从下一轮起也放在 skills 一项里，直到回合结束。
4. 可执行技能的工具和前提（provide）。工具按清单的入口生成，技能的代码用这里交给它的 call 去调用原来的工具。
这是完整版，实验 7 讲的是这里的全部内容。
"""
import hashlib
import importlib.util
import json
from pathlib import Path

from harness.gate import check
from harness.loop import execute, verified
from harness.tool import Tool

LIBRARY = Path(__file__).resolve().parents[1] / "experiments" / "so101" / "sim" / "skills"   # 共用的技能库
STATUS = {"verified": "已验证", "trial": "试用", "retired": "停用"}


def parse(folder):
    """读入一个技能包：说明文件开头的名称和描述，后面的正文，以及清单。"""
    folder = Path(folder)
    head, body = (folder / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[1:]
    fields = dict(line.split(": ", 1) for line in head.strip().splitlines())
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return {"name": fields["name"], "description": fields["description"], "body": body.strip(),
            "manifest": manifest, "folder": folder}


def digest(folder):
    """技能包里各个文件内容的摘要。验证记录和 Python 的缓存不算在里面。"""
    files = sorted(path for path in Path(folder).rglob("*")
                   if path.is_file() and not {"records", "__pycache__"} & set(path.relative_to(folder).parts))
    total = hashlib.sha256()
    for path in files:
        total.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return total.hexdigest()[:16]


def status(skill, robot):
    """这个版本在这台机器人上的状态：verified（已验证）、trial（试用）或者 retired（停用）。

    依据是验证记录，一台机器人一个版本一个文件。没有记录是试用。记录里存着检查时技能包的摘要，
    技能包改过而版本没有改时，摘要和记录里的不同，这份记录失效，状态也是试用。
    """
    manifest = skill["manifest"]
    path = skill["folder"] / manifest.get("records", "records/") / f"{robot}-{manifest['version']}.json"
    if not path.exists():
        return "trial"
    record = json.loads(path.read_text(encoding="utf-8"))
    return record["status"] if record["digest"] == digest(skill["folder"]) else "trial"


def load(robot, tools, trial=False, library=LIBRARY):
    """读入技能库，按清单筛选。返回提供的各条技能，以及没有提供的各条和原因。trial 为真时，试用的版本也提供。"""
    names = {tool.name for tool in tools}
    offered, dropped = [], []
    for folder in sorted(path for path in Path(library).iterdir() if (path / "SKILL.md").exists()):
        skill = parse(folder)
        manifest = skill["manifest"]
        skill["status"] = status(skill, robot)
        missing = [name for name in manifest["requires"] if name not in names]
        if robot not in manifest["robots"]:
            dropped.append((skill, f"适用的机器人是 {'、'.join(manifest['robots'])}，不是 {robot}"))
        elif missing:
            dropped.append((skill, f"依赖的工具 {'、'.join(missing)} 这台机器人没有"))
        elif skill["status"] != "verified" and not (trial and skill["status"] == "trial"):
            dropped.append((skill, f"这个版本在这台机器人上的状态是{STATUS[skill['status']]}"))
        else:
            offered.append(skill)
    return offered, dropped


def selecting(select, offered):
    """包在 select 的外面：输入里增加 skills 一项，是提供的各条技能的名称和描述。

    用 read_skill 读过的技能另有正文 body。读过哪几条是从全部历史里找出来的，所以历史截短以后正文仍然在输入里。
    """
    def chosen(instruction, observation, steps, state=None, experience=()):
        view = select(instruction, observation, steps, state, experience)
        read = {step["call"]["arguments"].get("name") for step in steps
                if step["call"]["name"] == "read_skill" and step["result"]["accepted"]}
        view["skills"] = [{"name": skill["name"], "description": skill["description"],
                           **({"body": skill["body"]} if skill["name"] in read else {})} for skill in offered]
        return view

    return chosen


def provide(offered, tools, rules, observe, now, record, state=None, remember=None, cancelled=None, scope=True):
    """把提供的各条技能接到工具和前提上，返回新的工具和前提。

    增加的工具是 read_skill 和各条可执行技能的入口，增加的前提是各条可执行技能的前置条件。
    scope 为假时不加这些前提，只用来对照。
    """
    def read_skill(name):
        return {"name": name, "loaded": True}

    extra, conditions = [], []
    if offered:
        extra.append(Tool("read_skill", "读入一条技能的正文。正文从下一轮起列在输入里这条技能的下面，直到任务结束。",
                          {"type": "object",
                           "properties": {"name": {"type": "string", "description": "技能的名称",
                                                   "enum": [skill["name"] for skill in offered]}},
                           "required": ["name"]},
                          read_skill))
    for skill in offered:
        if "entry" in skill["manifest"]:
            tool, condition = executable(skill, tools, rules, observe, now, record, state, remember, cancelled)
            extra.append(tool)
            conditions.append(condition)
    return tools + extra, rules + (conditions if scope else [])


def caller(within, tools, rules, observe, now, record, state=None, remember=None, guard=None):
    """返回交给技能的函数 call：调用一个原来的工具，返回它的结果。

    每次调用都照循环的做法处理：经过门控，通过了才执行，用工具上的 verify 判断效果，在执行记录里记一行，并按结果更新状态。
    记下的一行没有编号，多一项 within，写明是在哪个工具里面调用的。guard 是可选的函数，它返回了原因，这次调用就不受理。
    """
    def call(name, **arguments):
        request, before = {"name": name, "arguments": arguments}, observe()
        reason = guard() if guard else None
        result = {"accepted": False, "reason": reason} if reason else execute(tools, request, before, rules)
        after = observe()
        result = verified(tools, request, result, before, after)
        record.add("tool_call", **request, within=within, result=result, observation=after)
        if remember:   # 技能里面的调用同样更新状态，改动了的条目记进执行记录
            old = dict(state.facts)
            remember(state, request, result, after, now())
            changed = [fact for key, fact in state.facts.items() if fact != old.get(key)]
            if changed:
                record.add("state", changed=changed)
        return result

    return call


def executable(skill, tools, rules, observe, now, record, state, remember, cancelled):
    """按清单的入口用一条可执行技能的代码生成一个工具，另外返回一条前提：它的前置条件。

    技能只能用清单的 requires 里列出的工具。它的代码拿到两个函数：call 调用一个工具，allowed 只让一次调用经过门控，不执行。
    执行上限和取消在两次调用之间检查：到了上限或者任务已经取消，后面的调用都不受理，技能的代码据此停下。
    """
    manifest, entry = skill["manifest"], skill["manifest"]["entry"]
    spec = importlib.util.spec_from_file_location(entry["tool"], skill["folder"] / entry["file"])
    code = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(code)
    needed = [tool for tool in tools if tool.name in manifest["requires"]]
    limit = manifest["scope"]["limit_seconds"]

    def allowed(name, **arguments):
        return check(needed, name, arguments, observe(), rules)

    def function(**arguments):
        began = now()

        def guard():
            if cancelled and cancelled():
                return "任务已经被取消"
            if now() - began > limit:
                return f"这条技能已经执行了 {now() - began:.1f} 秒，超过了 {limit:g} 秒的执行上限"

        call = caller(entry["tool"], needed, rules, observe, now, record, state, remember, guard)
        return getattr(code, entry["tool"])(call, **arguments)

    def condition(name, arguments, observation):
        if name == entry["tool"]:
            call = caller(entry["tool"], needed, rules, observe, now, record, state, remember)
            return code.applicable(call, allowed, **arguments)

    tool = Tool(entry["tool"], skill["description"] + "返回 " + entry["returns"] + "。", entry["parameters"], function,
                usage=f"这是技能 {skill['name']} 的代码。调用之前先用 read_skill 读这条技能的正文。", verify=code.achieved)
    return tool, condition
