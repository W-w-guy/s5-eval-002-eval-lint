# -*- coding: utf-8 -*-
"""eval-lint：校验 evals/suites/{suite_key}/ 下的 suite.yaml 与 cases.jsonl。

六类错误都必须**带文件名与行号**：
  1) JSON 非法
  2) 缺少必填字段
  3) 要点少于 3 条
  4) case_key 重复（套件内唯一）
  5) tag 不在白名单
  6) context 引用的文件不存在

退出码：0 全通过；1 有错误；2 路径或文件缺失（区别于「校验不通过」）。
输出格式固定为 `路径:行号: 错误码 说明`，便于机器解析与人工定位。
"""
from __future__ import annotations
import io, json, os, sys

# 直接 `python app/cmd/eval_lint.py` 跑时，sys.path 是 app/cmd/，
# 找不到顶层 app 包；用 -m 跑时 sys.path 是仓库根。两种入口都要能用，
# 所以显式把仓库根插到最前面（按文件位置算，不依赖 cwd）。
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
HERE = _ROOT

# Windows 控制台/管道默认按 GBK 解码子进程输出，中文会变成乱码。
# 统一把本进程的 stdout/stderr 设成 UTF-8，父进程用 encoding="utf-8" 读即可。
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass
from app.case_validator import validate_case

DEFAULT_TAGS = os.path.join(HERE, "evals", "tags.whitelist.json")

# 错误码：与夹具目录名一一对应，便于测试逐类断言
E_JSON = "E001_JSON"
E_FIELD = "E002_FIELD"
E_POINTS = "E003_POINTS"
E_DUPKEY = "E004_DUPKEY"
E_TAG = "E005_TAG"
E_CTXFILE = "E006_CTXFILE"
E_SUITE = "E007_SUITE"


def _ctx_exists(rel_path):
    """context 里引用的文件按【仓库根】解析，不按 cwd。

    为什么必须这样：如果按 cwd 解析，买家在别的目录跑 eval-lint 会得到
    完全不同的结论（同一份文件一会儿"存在"一会儿"不存在"），
    这是不可复现的缺陷。实测踩过——在仓库外跑时每类错误都多出一堆
    E006 噪音，把真正要报的那条埋掉。
    绝对路径原样判断，相对路径一律以仓库根为基准。
    """
    if os.path.isabs(rel_path):
        return os.path.exists(rel_path)
    return os.path.exists(os.path.join(HERE, rel_path))


def _is_suite_dir(p):
    return (os.path.exists(os.path.join(p, "suite.yaml"))
            or os.path.exists(os.path.join(p, "cases.jsonl")))


def _expand_suite_dirs(p):
    """把传入路径展开成套件目录列表。

    三种情况都要支持：
      1) 传套件目录本身（含 suite.yaml 或 cases.jsonl）-> 就是它
      2) 传父目录（如 evals/suites）-> 枚举其下含 suite.yaml/cases.jsonl 的子目录
      3) 传不存在的路径 -> 返回 None，由调用方判 2
    只认 1) 与 2)，避免把 context/ 这类数据子目录也当成套件（实测踩过）。
    """
    if not os.path.exists(p):
        return None
    if os.path.isfile(p):
        return None
    if _is_suite_dir(p):
        return [p]
    return [os.path.join(p, d) for d in sorted(os.listdir(p))
            if os.path.isdir(os.path.join(p, d)) and _is_suite_dir(os.path.join(p, d))]


def load_tags(path=DEFAULT_TAGS):
    with io.open(path, encoding="utf-8") as f:
        return set(json.load(f)["tags"])


def _rel(p):
    """输出相对路径，跨平台一致（统一用 /）。"""
    try:
        return os.path.relpath(p, HERE).replace(os.sep, "/")
    except ValueError:
        return p.replace(os.sep, "/")


def lint_suite(suite_dir, tags=None):
    """返回 (errors, stats)。errors 元素为 (relpath, lineno, code, message)。"""
    tags = tags if tags is not None else load_tags()
    errors = []
    stats = {"cases": 0, "suites": 0}

    suite_yaml = os.path.join(suite_dir, "suite.yaml")
    cases_jsonl = os.path.join(suite_dir, "cases.jsonl")

    # --- suite.yaml
    if not os.path.exists(suite_yaml):
        errors.append((_rel(suite_yaml), 0, E_SUITE, "缺少 suite.yaml"))
    else:
        ok, err, lineno = validate_suite_yaml(suite_yaml)
        stats["suites"] += 1
        if not ok:
            errors.append((_rel(suite_yaml), lineno, E_SUITE, err))

    # --- cases.jsonl
    if not os.path.exists(cases_jsonl):
        errors.append((_rel(cases_jsonl), 0, E_SUITE, "缺少 cases.jsonl"))
        return errors, stats

    seen_keys = {}   # case_key -> 首次出现的行号
    with io.open(cases_jsonl, encoding="utf-8", errors="replace") as f:
        for lineno, line in enumerate(f, start=1):
            raw = line.rstrip("\n")
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError as e:
                errors.append((_rel(cases_jsonl), lineno, E_JSON,
                               "JSON 非法：%s（第 %d 列）" % (e.msg, e.colno)))
                continue
            stats["cases"] += 1

            for path, msg in validate_case(obj, tags_whitelist=tags,
                                           ctx_exists=_ctx_exists):
                code = E_FIELD
                if path == "expected_points" and "要点数" in msg:
                    code = E_POINTS
                elif path == "tags":
                    code = E_TAG
                elif path.startswith("context"):
                    code = E_CTXFILE
                errors.append((_rel(cases_jsonl), lineno, code, "%s %s" % (path, msg)))

            # case_key 套件内唯一（跨行比较，必须自己带行号）
            ck = obj.get("case_key") if isinstance(obj, dict) else None
            if isinstance(ck, str) and ck:
                if ck in seen_keys:
                    errors.append((_rel(cases_jsonl), lineno, E_DUPKEY,
                                   "case_key 重复：%r，首次出现在第 %d 行"
                                   % (ck, seen_keys[ck])))
                else:
                    seen_keys[ck] = lineno

    errors.sort(key=lambda x: (x[0], x[1], x[2]))
    return errors, stats


def validate_suite_yaml(path):
    """校验 suite.yaml 的六个必填键。返回 (ok, message, lineno)。

    YAML 用极简解析：只支持 `key: value` 与注释。刻意不引入 PyYAML，
    因为本单交付要能在只有标准库的机器上复跑；真实集成时换成 PyYAML 只需改这一个函数。
    """
    want = ("suite_key", "tool", "version", "description", "pass_threshold", "scorer")
    got = {}
    with io.open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            s = line.split("#", 1)[0].rstrip("\n")
            if not s.strip():
                continue
            if ":" not in s:
                return False, "suite.yaml 第 %d 行不是 key: value 形式" % lineno, lineno
            k, v = s.split(":", 1)
            k = k.strip()
            got[k] = (v.strip(), lineno)
    for k in want:
        if k not in got:
            return False, "suite.yaml 缺少必填键 %s" % k, 0
    try:
        v = int(got["version"][0])
        if v < 1:
            raise ValueError
    except ValueError:
        return False, "suite.yaml version 必须是 ≥1 的整数", got["version"][1]
    try:
        th = float(got["pass_threshold"][0])
        if not (0 <= th <= 1):
            raise ValueError
    except ValueError:
        return False, "suite.yaml pass_threshold 必须在 0~1 之间", got["pass_threshold"][1]
    if got["scorer"][0] not in ("points", "exact", "f1"):
        return False, "suite.yaml scorer 必须是 points/exact/f1", got["scorer"][1]
    return True, "ok", 0


def main(argv):
    paths = argv[1:] or [os.path.join(HERE, "evals", "suites")]
    total_err = 0
    total_cases = 0
    for p in paths:
        suite_dirs = _expand_suite_dirs(p)
        if suite_dirs is None:
            print("%s: 路径不存在" % _rel(p))
            return 2
        if not suite_dirs:
            print("%s: 没有找到任何套件目录（既无 suite.yaml 也无 cases.jsonl）" % _rel(p))
            return 2
        for sd in suite_dirs:
            errors, stats = lint_suite(sd)
            total_cases += stats["cases"]
            for rel, lineno, code, msg in errors:
                print("%s:%d: %s %s" % (rel, lineno, code, msg))
            total_err += len(errors)
    if total_err:
        print("\nFAIL %d 个错误（共检查 %d 条用例）" % (total_err, total_cases))
        return 1
    print("OK 0 个错误（共检查 %d 条用例）" % total_cases)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
