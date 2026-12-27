"""SO-101 仿真实验共享排版、技能白名单隔离复制与静态入库核查。"""
import ast
import importlib
import json
import shutil
import sys
import unicodedata
from pathlib import Path

SO101_DIR = Path(__file__).resolve().parents[1]
EXPERIMENTS = SO101_DIR.parent
REPO = EXPERIMENTS.parent
SIM_DIR = SO101_DIR / "sim"
RECORDINGS_DIR = SO101_DIR / "recordings"
SKILLS_SRC = SO101_DIR / "skills"

SCORE_HEADER = "独立评分核验"

# 严格按 Git 跟踪白名单复制技能文件，杜绝 macOS .DS_Store 等隐藏文件改写 SHA-256 摘要
TRACKED_SKILL_FILES = {
    "check-by-image": ("SKILL.md", "manifest.json"),
    "pick-moving-block": ("SKILL.md", "manifest.json"),
    "place-block": ("SKILL.md", "manifest.json", "place_on.py"),
    "stack-blocks": ("SKILL.md", "manifest.json"),
}
REQUIRED_MANIFEST_KEYS = ("id", "version", "robots", "requires", "scope", "records")


def _ensure_experiments_on_path():
    for entry in (str(SO101_DIR), str(SIM_DIR), str(EXPERIMENTS), str(REPO)):
        if entry not in sys.path:
            sys.path.insert(0, entry)


def _width(text):
    return sum(2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1 for ch in str(text))


def _tab_table(headers, rows, stops):
    """按 8 字符制表位格式化无边框对照表，保证终端与浏览器零漂移对齐。"""
    def fmt_row(cells):
        parts = []
        for i, cell in enumerate(cells):
            s = str(cell)
            if i == len(cells) - 1:
                parts.append(s)
            else:
                w = _width(s)
                tabs = max(1, (stops[i] - w + 7) // 8)
                parts.append(s + "\t" * tabs)
        return "".join(parts)

    return "\n".join([fmt_row(headers), *(fmt_row(row) for row in rows)])


def tab_table_drift_errors(table, cjk_widths=(1.50, 1.75, 2.00)):
    """检查 8 字符制表位表格在不同 CJK 字宽（1.50–2.00）下是否零漂移，返回异常列表。"""
    lines = [line for line in table.splitlines() if line]
    if len(lines) < 2:
        return []

    def col_starts(line, cjk_w):
        cols, x = [], 0.0
        for i, ch in enumerate(line):
            if ch == "\t":
                x = (int(x) // 8 + 1) * 8
                continue
            if i == 0 or line[i - 1] == "\t":
                cols.append(int(x))
            x += cjk_w if _width(ch) == 2 else 1.0
        return cols

    errors = []
    for cjk_w in cjk_widths:
        expected = col_starts(lines[0], cjk_w)
        for idx, row_line in enumerate(lines[1:], 1):
            got = col_starts(row_line, cjk_w)
            if got != expected:
                errors.append(f"cjk_w={cjk_w} 第 {idx} 行列起点 {got} != 表头 {expected}")
    return errors


def load_archived_skill_record(skill_id="place-block", robot="so101", version="1.0.0"):
    """读取归档在 experiments/so101/recordings/skills/ 下的真实技能验证记录。"""
    path = RECORDINGS_DIR / "skills" / skill_id / f"{robot}-{version}.json"
    if not path.is_file():
        raise FileNotFoundError(f"找不到归档验证记录：{path}")
    return json.loads(path.read_text(encoding="utf-8"))


def stage_skill_library(dest, include_archived=False, source_root=None):
    """按白名单将技能库复制到隔离目录，绝不携带 .DS_Store / __pycache__ / 旧 records。

    当 include_archived=True 时，将 experiments/so101/recordings/skills/ 中已验证的归档记录
    一并复制到对应技能的 records/ 目录，并校验摘要与干净副本逐字节一致。
    """
    _ensure_experiments_on_path()
    from harness import skills as hskills

    src_root = Path(source_root) if source_root is not None else SKILLS_SRC
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)

    for skill_name, rel_files in TRACKED_SKILL_FILES.items():
        s_dir = src_root / skill_name
        if not s_dir.is_dir():
            continue
        d_dir = dest / skill_name
        d_dir.mkdir(parents=True, exist_ok=True)
        for rel in rel_files:
            src_file = s_dir / rel
            if not src_file.is_file():
                raise FileNotFoundError(f"技能包缺少受控文件：{src_file}")
            dst_file = d_dir / rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)

        if include_archived:
            arch_dir = RECORDINGS_DIR / "skills" / skill_name
            if arch_dir.is_dir():
                rec_dir = d_dir / "records"
                rec_dir.mkdir(parents=True, exist_ok=True)
                actual_digest = hskills.digest(d_dir)
                for rec_file in sorted(arch_dir.glob("*.json")):
                    rec = json.loads(rec_file.read_text(encoding="utf-8"))
                    if rec.get("digest") != actual_digest:
                        raise ValueError(
                            f"归档验证记录摘要不匹配：{skill_name} 归档={rec.get('digest')} 实算={actual_digest}"
                        )
                    shutil.copy2(rec_file, rec_dir / rec_file.name)
    return dest


def check_skill_static(folder, robot="so101", task="stack"):
    """只执行入库检查的第 1 层（格式）和第 2 层（依赖），不跑 200 回合回归、不写 records/。

    校验逻辑与 experiments/so101/sim/tools/check_skill.py:49-118 完全一致，供教学展示与测试安全复用。
    """
    _ensure_experiments_on_path()
    from harness import skills as hskills
    from harness.gate import TYPES

    folder = Path(folder).resolve()

    # 第 1 层：格式
    page = folder / "SKILL.md"
    text = page.read_text(encoding="utf-8") if page.exists() else ""
    head = text.split("---\n", 2)[1] if text.count("---\n") >= 2 else ""
    missing_head = [key for key in ("name", "description")
                    if not any(line.startswith(key + ": ") for line in head.splitlines())]
    if missing_head:
        return {"passed": False, "layer1": (False, f"格式：说明文件的开头没有 {'、'.join(missing_head)}"),
                "layer2": None, "skill": None, "digest": None}
    try:
        skill = hskills.parse(folder)
    except Exception as error:
        return {"passed": False, "layer1": (False, f"格式：技能包读不出来，{type(error).__name__}：{error}"),
                "layer2": None, "skill": None, "digest": None}

    manifest = skill["manifest"]
    missing_keys = [key for key in REQUIRED_MANIFEST_KEYS if key not in manifest]
    if missing_keys:
        return {"passed": False, "layer1": (False, f"格式：清单缺少 {'、'.join(missing_keys)}"),
                "layer2": None, "skill": None, "digest": None}
    if not 0 < len(skill["name"]) <= 64 or not 0 < len(skill["description"]) <= 1024 or not skill["body"]:
        return {"passed": False, "layer1": (False, "格式：说明文件要有名称（不超过 64 个字符）、描述（不超过 1024 个字符）和正文"),
                "layer2": None, "skill": None, "digest": None}
    if not skill["name"] == manifest["id"] == folder.name:
        return {"passed": False,
                "layer1": (False, f"格式：说明文件的名称 {skill['name']}、清单的标识 {manifest['id']} 和文件夹的名称 {folder.name} 要相同"),
                "layer2": None, "skill": None, "digest": None}
    same = [other.name for other in folder.parent.iterdir()
            if other != folder and (other / "manifest.json").exists()
            and json.loads((other / "manifest.json").read_text(encoding="utf-8")).get("id") == manifest["id"]]
    if same:
        return {"passed": False, "layer1": (False, f"格式：标识 {manifest['id']} 和技能库里的 {'、'.join(same)} 重复"),
                "layer2": None, "skill": None, "digest": None}
    layer1_note = (f"格式：名称 {skill['name']}，版本 {manifest['version']}，"
                   f"描述 {len(skill['description'])} 个字符，正文 {len(skill['body'])} 个字符")

    # 第 2 层：依赖
    task_mod = importlib.import_module(f"tasks.{task}")
    package = importlib.import_module(f"robots.{robot}")
    rob = package.connect(task_mod.World(0))
    tools = importlib.import_module(f"robots.{robot}.tools").tools(rob)
    if (Path(package.__file__).parent / "lower.py").exists():
        tools += importlib.import_module(f"robots.{robot}.lower").tools(rob)
    names = {tool.name for tool in tools}

    if robot not in manifest["robots"]:
        l2 = (False, f"依赖：清单里适用的机器人是 {'、'.join(manifest['robots'])}，没有 {robot}")
    else:
        missing_tools = [name for name in manifest["requires"] if name not in names]
        if missing_tools:
            l2 = (False, f"依赖：依赖的工具 {'、'.join(missing_tools)} 这台机器人没有")
        elif "entry" not in manifest:
            l2 = (True, f"依赖：依赖的 {len(manifest['requires'])} 个工具都有；这是一条文本技能，没有代码")
        else:
            entry = manifest["entry"]
            tree = ast.parse((folder / entry["file"]).read_text(encoding="utf-8"))
            defined = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
            lacking = [name for name in (entry["tool"], "applicable", "achieved") if name not in defined]
            if lacking:
                l2 = (False, f"依赖：{entry['file']} 里没有函数 {'、'.join(lacking)}")
            else:
                properties = entry["parameters"].get("properties", {})
                wrong = [key for key, spec in properties.items()
                         if spec.get("type") not in TYPES or not spec.get("description")]
                if wrong or not set(entry["parameters"].get("required", [])) <= set(properties):
                    l2 = (False, f"依赖：入口的参数不合规定：{'、'.join(wrong) or 'required 里有 properties 里没有的参数'}")
                else:
                    imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                                if isinstance(node, ast.Import) for alias in node.names}
                    imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                                 if isinstance(node, ast.ImportFrom) and node.module}
                    outside = sorted(imported & {"robots", "tasks", "harness", "mujoco"})
                    if outside:
                        l2 = (False, f"依赖：代码引用了 {'、'.join(outside)}，技能的代码只能通过工具接触机器人")
                    else:
                        used = {node.args[0].value for node in ast.walk(tree)
                                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                                and node.func.id in ("call", "allowed")
                                and node.args and isinstance(node.args[0], ast.Constant)}
                        undeclared = sorted(used - set(manifest["requires"]))
                        if undeclared:
                            l2 = (False, f"依赖：代码里用到的工具 {'、'.join(undeclared)} 没有写进清单的 requires")
                        else:
                            l2 = (True, f"依赖：依赖的 {len(manifest['requires'])} 个工具都有；入口 {entry['tool']} 可以导入，代码里用到的工具都在清单里")

    return {
        "passed": bool(l2[0]),
        "layer1": (True, layer1_note),
        "layer2": l2,
        "skill": skill,
        "digest": hskills.digest(folder),
    }
