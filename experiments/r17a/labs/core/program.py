"""Restricted Python runner and precondition evaluator for Lab 7.

Programs are checked against a strict AST whitelist, then executed inside an
isolated child process (`python -I -B`) with API keys stripped from the
environment, CPU/memory limits applied, and tool invocations mediated strictly
over JSON-line RPC (`call(name, **kwargs)`).
"""
import ast
import copy
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time

ALLOWED_TOOLS = ("look", "store", "resume")
VALID_RETURNS = ("stored", "not_stored", "unknown")
MAX_TICKS = 5000

NODES = (
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return,
    ast.Assign, ast.AugAssign, ast.AnnAssign, ast.For, ast.While, ast.If,
    ast.Break, ast.Continue, ast.Pass, ast.Expr, ast.Call, ast.keyword,
    ast.Name, ast.Load, ast.Store, ast.Constant, ast.Dict, ast.List,
    ast.Tuple, ast.Set, ast.Subscript, ast.Slice, ast.Compare, ast.cmpop,
    ast.BoolOp, ast.boolop, ast.UnaryOp, ast.unaryop, ast.BinOp, ast.Add,
    ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.IfExp,
    ast.JoinedStr, ast.FormattedValue, ast.ListComp, ast.DictComp,
    ast.SetComp, ast.GeneratorExp, ast.comprehension, ast.Attribute,
    ast.Try, ast.ExceptHandler, ast.Raise, ast.Global, ast.Nonlocal,
)
METHODS = frozenset(
    "get append items keys values index remove pop copy join startswith "
    "endswith strip split extend insert count lower upper update setdefault "
    "add discard sort reverse".split()
)
BUILTINS = {
    f.__name__: f for f in (
        len, range, min, max, sum, any, all, sorted, list, dict, set, tuple,
        str, int, float, bool, abs, round, enumerate, zip, isinstance,
        Exception, KeyError, ValueError, RuntimeError, reversed,
    )
}

EXPR_NODES = (
    ast.Expression, ast.BoolOp, ast.boolop, ast.UnaryOp, ast.unaryop,
    ast.Compare, ast.cmpop, ast.Subscript, ast.Constant, ast.Name, ast.Load,
    ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Call, ast.Attribute, ast.IfExp,
)


class Rejected(Exception):
    """The program or expression uses syntax outside the allowed subset."""


class Ended(BaseException):
    """Host ended the episode (e.g. budget exhausted); unwind cleanly."""


class Runaway(BaseException):
    """Loop/call tick limit exceeded."""


def count_code_lines(text):
    """Count non-empty, non-comment lines."""
    return sum(1 for ln in (text or "").splitlines()
               if ln.strip() and not ln.strip().startswith("#"))


def check_syntax(text, *, max_lines=None, require_recover=True):
    """Validate AST whitelist and return compiled code object."""
    if not isinstance(text, str) or not text.strip():
        raise Rejected("代码为空")
    if max_lines is not None:
        n = count_code_lines(text)
        if n > max_lines:
            raise Rejected(f"代码共 {n} 行（不含空行与注释），超过 {max_lines} 行上限")
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        raise Rejected(f"语法错误：{error.msg}（第 {error.lineno or '?'} 行）")

    has_recover = False
    for node in ast.walk(tree):
        if not isinstance(node, NODES):
            raise Rejected(f"不允许使用 {type(node).__name__}（第 {getattr(node, 'lineno', '?')} 行）")
        if isinstance(node, ast.Attribute) and node.attr not in METHODS:
            raise Rejected(f"不允许访问 .{node.attr}（第 {node.lineno} 行）")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise Rejected(f"不允许使用下划线开头的名称 {node.id}（第 {node.lineno} 行）")
        if isinstance(node, ast.FunctionDef):
            if node.name.startswith("_"):
                raise Rejected(f"不允许定义下划线开头的函数 {node.name}（第 {node.lineno} 行）")
            if node.name == "recover":
                has_recover = True
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            node.type = ast.Name("Exception", ast.Load())
        if isinstance(node, (ast.For, ast.While, ast.FunctionDef)):
            node.body.insert(0, ast.Expr(ast.Call(ast.Name("_tick", ast.Load()), [], [])))

    if require_recover and not has_recover:
        raise Rejected("未定义 recover(call, pen, rest) 函数")
    return compile(ast.fix_missing_locations(tree), "<recover>", "exec")


def check_precondition(expr, state):
    """Safely evaluate a precondition expression against progress summary `state`."""
    if not isinstance(expr, str) or not expr.strip():
        raise Rejected("前置条件表达式为空")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as error:
        raise Rejected(f"前置条件语法错误：{error.msg}")

    for node in ast.walk(tree):
        if not isinstance(node, EXPR_NODES):
            raise Rejected(f"前置条件不允许使用 {type(node).__name__}")
        if isinstance(node, ast.Name):
            if node.id.startswith("_") or node.id not in ("state", "len"):
                raise Rejected(f"前置条件只能使用 state（不允许名称 {node.id}）")
        if isinstance(node, ast.Attribute) and node.attr != "get":
            raise Rejected(f"前置条件不允许访问 .{node.attr}")
        if isinstance(node, ast.Call):
            fn = node.func
            ok_len = isinstance(fn, ast.Name) and fn.id == "len"
            ok_get = isinstance(fn, ast.Attribute) and fn.attr == "get"
            if not (ok_len or ok_get):
                raise Rejected("前置条件只允许调用 len() 或 .get()")

    code = compile(tree, "<precondition>", "eval")
    try:
        return bool(eval(code, {"__builtins__": {"len": len}}, {"state": copy.deepcopy(state)}))
    except Exception as error:
        raise Rejected(f"前置条件求值出错：{type(error).__name__}: {error}")


def validate_tool_call(name, args):
    """Enforce allowed tool list and parameter whitelist (blocks manual-only args)."""
    if not isinstance(name, str) or name not in ALLOWED_TOOLS:
        return f"程序不允许调用工具 {name!r}（仅允许 {'、'.join(ALLOWED_TOOLS)}）"
    if not isinstance(args, dict):
        return "工具参数必须是键值形式"
    if name == "store":
        extra = sorted(set(args) - {"pen"})
        if extra:
            return f"store 只接受 pen 参数，不允许传入 {'、'.join(extra)}"
        if "pen" not in args or not isinstance(args["pen"], str):
            return "store 必须传入字符串参数 pen"
    else:
        if args:
            return f"{name} 不接受参数，不允许传入 {'、'.join(sorted(args))}"
    return None


def _apply_child_limits(cpu_s, mem_mb):
    """Best-effort OS resource limits inside the isolated worker subprocess."""
    try:
        import resource
        if cpu_s:
            resource.setrlimit(resource.RLIMIT_CPU, (int(cpu_s), int(cpu_s)))
        if mem_mb and sys.platform != "darwin":
            # On Linux RLIMIT_AS caps virtual memory cleanly; macOS dyld maps large virtual regions.
            limit = int(mem_mb) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        elif mem_mb and sys.platform == "darwin":
            limit = int(mem_mb) * 1024 * 1024
            try:
                resource.setrlimit(resource.RLIMIT_DATA, (limit, limit))
            except (OSError, ValueError):
                pass
    except Exception:
        pass


def _worker_main():
    """Child process entrypoint: read init JSON, execute recover(), speak JSON-line RPC."""
    raw = sys.stdin.readline()
    if not raw:
        return
    req = json.loads(raw)
    _apply_child_limits(req.get("cpu_s", 10), req.get("mem_mb", 256))

    text = req["code"]
    pen = req["pen"]
    rest = req["rest"]
    max_ticks = int(req.get("max_ticks", MAX_TICKS))
    printed = []
    ticks = 0

    def emit(msg):
        sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def tick():
        nonlocal ticks
        ticks += 1
        if ticks > max_ticks:
            raise Runaway

    def call(name, **kwargs):
        tick()
        emit({"type": "call", "name": name, "args": kwargs})
        line = sys.stdin.readline()
        if not line:
            raise Ended
        reply = json.loads(line)
        if reply.get("ended"):
            raise Ended
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply["result"]

    def safe_print(*args, **_kwargs):
        if len(printed) < 50:
            printed.append(" ".join(map(str, args)))

    stopped = "returned"
    returned = None
    error = None
    try:
        code = check_syntax(text, require_recover=True)
        space = {
            "__builtins__": {**BUILTINS, "print": safe_print},
            "_tick": tick,
        }
        exec(code, space)
        fn = space.get("recover")
        if not callable(fn):
            raise Rejected("recover 不是可调用函数")
        returned = fn(call, pen, list(rest))
    except Rejected as exc:
        stopped, error = "rejected", str(exc)
    except Ended:
        stopped = "budget_ended"
    except Runaway:
        stopped, error = "runaway", f"循环或步数超过 {max_ticks} 次上限"
    except Exception as exc:
        stopped, error = "crashed", f"{type(exc).__name__}: {exc}"

    emit({
        "type": "done",
        "stopped": stopped,
        "returned": returned if isinstance(returned, (str, int, float, bool, type(None))) else repr(returned),
        "printed": printed,
        "error": error,
    })


def run_program(text, call_fn, pen, rest, *, max_lines=None, max_ticks=MAX_TICKS,
                slice_timeout_s=5.0, cpu_s=10, mem_mb=256):
    """Check syntax and run `recover(call, pen, rest)` in an isolated subprocess.

    `call_fn(name, args)` runs in the host process and returns `(result_dict, episode_ended)`.
    The child process receives no API keys or host objects and communicates solely via JSON lines.
    """
    out = dict(
        code=text,
        calls=[],
        printed=[],
        stopped="returned",
        returned=None,
        error=None,
    )
    try:
        check_syntax(text, max_lines=max_lines, require_recover=True)
    except Rejected as exc:
        out.update(stopped="rejected", error=str(exc))
        return out

    clean_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONIOENCODING": "utf-8",
    }
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=clean_env,
        bufsize=1,
    )
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)

    def read_line_with_timeout(timeout_s):
        deadline = time.monotonic() + timeout_s
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return None, True
            events = sel.select(timeout=rem)
            if events:
                return proc.stdout.readline(), False

    try:
        init = dict(code=text, pen=pen, rest=list(rest), max_ticks=max_ticks,
                    cpu_s=cpu_s, mem_mb=mem_mb)
        proc.stdin.write(json.dumps(init, ensure_ascii=False) + "\n")
        proc.stdin.flush()

        while True:
            line, timed_out = read_line_with_timeout(slice_timeout_s)
            if timed_out:
                proc.kill()
                out.update(stopped="timeout", error=f"单段计算超过 {slice_timeout_s:.1f} 秒上限")
                return out
            if not line:
                err_txt = proc.stderr.read().strip()
                out.update(stopped="crashed", error=err_txt or "子进程意外退出")
                return out
            msg = json.loads(line)
            mtype = msg.get("type")
            if mtype == "call":
                name = msg.get("name")
                args = msg.get("args")
                bad = validate_tool_call(name, args)
                if bad:
                    refused = {"refused": bad}
                    out["calls"].append(dict(name=name, arguments=args, result=refused))
                    proc.stdin.write(json.dumps({"result": refused, "ended": False}, ensure_ascii=False) + "\n")
                    proc.stdin.flush()
                    continue
                result, ended = call_fn(name, args)
                out["calls"].append(dict(name=name, arguments=args, result=copy.deepcopy(result)))
                proc.stdin.write(json.dumps({"result": result, "ended": bool(ended)}, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                if ended:
                    # Wait briefly for worker's final done message
                    tail, _ = read_line_with_timeout(1.0)
                    if tail:
                        try:
                            done = json.loads(tail)
                            out["printed"] = done.get("printed", [])
                        except ValueError:
                            pass
                    out["stopped"] = "budget_ended"
                    return out
            elif mtype == "done":
                out["stopped"] = msg.get("stopped", "returned")
                out["returned"] = msg.get("returned")
                out["printed"] = msg.get("printed", [])
                out["error"] = msg.get("error")
                if out["stopped"] == "returned" and out["returned"] not in VALID_RETURNS:
                    out["stopped"] = "invalid_return"
                    out["error"] = f"返回值 {out['returned']!r} 不在允许范围（{'、'.join(VALID_RETURNS)}）内"
                return out
    finally:
        sel.close()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    if "--worker" in sys.argv:
        _worker_main()
