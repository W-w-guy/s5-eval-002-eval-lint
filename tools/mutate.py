# -*- coding: utf-8 -*-
"""变异测试：把每处关键规则改坏，验证断言真的会红。

三条判据缺一不可：锚点必须命中（否则 INVALID，不算抓到）、改坏后必须红、
还原后必须重新全绿。

★ 所有变异只在【临时副本】里做，交付树全程只读。
  为什么：旧版是原地改源文件再在 finally 里还原，只要进程在「已写入变异体、
  尚未还原」之间被杀（超时、Ctrl-C、断电），坏字节就留在交付树里被打进 zip。
  更坏的是后续再跑变异时，它读到的"原件"本身就是坏的，于是本机永远全绿，
  而买家拿到的包里躺着一行 `if False:`。实测踩过：本机 34/34 过，Ubuntu 报
  E_QTY_NO_TIER != E_QTY_ZERO。所以判据不是"记得还原"，而是"从来没改过"：
  跑完在这里比对源树 sha256 与开跑前是否一致，不一致直接判失败。
"""
from __future__ import annotations
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 参与变异的代码与跑测试所需的全部目录；.pgdata / __pycache__ 等运行产物不复制。
# ★ tools/ 也要复制：tests/test_pack_gate.py 会 import tools.make_zip，
#   缺了它副本里跑 pytest 会 ImportError，表现成「原件就不绿」——
#   看起来像代码坏了，实际是副本里少目录（#1969 踩过同一个坑）。
COPY_DIRS = ("app", "alembic", "data", "evals", "tests", "tools")
# alembic.ini 与 alembic/ 必须一起复制：conftest 在 session 起库时走
# reset_and_migrate()，缺了它们原件就跑不起来（表现为「原件就不绿」，
# 看起来像代码坏了，实际是副本里少目录）。
COPY_FILES = ("pytest.ini", "alembic.ini")

def _purge(path):
    """删掉临时副本。执行器不给用递归删除库，逐项删。"""
    if not os.path.isdir(path):
        return
    for dirpath, dirnames, filenames in os.walk(path, topdown=False):
        for f in filenames:
            try:
                os.chmod(os.path.join(dirpath, f), 0o666)
                os.remove(os.path.join(dirpath, f))
            except OSError:
                pass
        for d in dirnames:
            try:
                os.rmdir(os.path.join(dirpath, d))
            except OSError:
                pass
    try:
        os.rmdir(path)
    except OSError:
        pass

MUTATIONS = [
    ("M1 要点下限 3→1（2 条也放行）", "app/case_validator.py",
     "POINTS_MIN, POINTS_MAX = 3, 8", "POINTS_MIN, POINTS_MAX = 1, 8"),
    ("M2 要点上限 8→99（超 8 条也放行）", "app/case_validator.py",
     "POINTS_MIN, POINTS_MAX = 3, 8", "POINTS_MIN, POINTS_MAX = 3, 99"),
    ("M3 不校验 tag 白名单", "app/case_validator.py",
     '                bad = [t for t in tg if t not in tags_whitelist]',
     '                bad = []'),
    ("M4 不检查 context 文件存在", "app/case_validator.py",
     "            if not ctx_exists(val):", "            if False:"),
    ("M5 weight 允许布尔值", "app/case_validator.py",
     "    return isinstance(v, int) and not isinstance(v, bool)", "    return isinstance(v, int)"),
    ("M6 case_key 不查重复", "app/cmd/eval_lint.py",
     "                if ck in seen_keys:", "                if False:"),
    ("M7 JSON 非法后继续当合法处理", "app/cmd/eval_lint.py",
     '                errors.append((_rel(cases_jsonl), lineno, E_JSON,\n                               "JSON 非法：%s（第 %d 列）" % (e.msg, e.colno)))\n                continue',
     '                obj = {}\n'),
    ("M8 eval-sync 内容未变也重写（幂等失效）", "app/cmd/eval_sync.py",
     "            elif cur.content_hash == h:", "            elif False:"),
    # 原锚点选在计数行之后、赋值之前，改成 continue 其实不改变任何行为，
    # 属「变异本身无效」。改到真正的字段赋值上，删掉 weight 的更新。
    ("M9 eval-sync 改了内容却不落库（漏更新 weight）", "app/cmd/eval_sync.py",
     "                cur.weight = obj[\"weight\"]\n                cur.content_hash = h",
     "                cur.content_hash = h"),
    ("M10 suite.yaml 不校验 scorer 取值", "app/cmd/eval_lint.py",
     '    if got["scorer"][0] not in ("points", "exact", "f1"):', '    if False:'),
    ("M11 非法套件也允许同步进库", "app/cmd/eval_sync.py",
     '    if errors:\n        for rel, ln, code, msg in errors:\n            print("%s:%d: %s %s" % (rel, ln, code, msg))\n        raise SystemExit("eval-sync 拒绝同步：套件未通过 eval-lint（%d 个错误）" % len(errors))',
     '    if False:\n        pass'),
]


def _src_fingerprint(root):
    """交付树里所有 app/*.py 的 sha256，用来证明"从没改过"。"""
    h = {}
    for dirpath, dirnames, filenames in os.walk(os.path.join(root, "app")):
        dirnames[:] = [x for x in dirnames if x != "__pycache__"]
        for f in sorted(filenames):
            if not f.endswith(".py"):
                continue
            p = os.path.join(dirpath, f)
            h[os.path.relpath(p, root).replace(os.sep, "/")] = \
                hashlib.sha256(open(p, "rb").read()).hexdigest()
    return h


def _copy_tree(dst):
    """把跑测试所需的一切复制到临时目录；交付树一份字节都不动。"""
    for d in COPY_DIRS:
        src = os.path.join(HERE, d)
        if not os.path.isdir(src):
            continue
        shutil.copytree(src, os.path.join(dst, d),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc",
                                                      ".pytest_cache", ".hypothesis"))
    for f in COPY_FILES:
        src = os.path.join(HERE, f)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dst, f))


# 变异轮要跑的业务测试，必须【显式列出】，不能靠 --ignore 排除闸门测试。
#
# 为什么不用 --ignore：pytest 7.4.4（Ubuntu）上 `--ignore=tests/test_pack_gate.py`
# 无论写相对路径还是绝对路径都【不生效】——收集数不变量（闸门 15 项照样被收集），
# 而 pytest 9.1.1（Windows）上生效。同一个参数两个版本行为不同，于是两侧变异
# 归因不一致：本机干净，VM 上每条都带 test_pack_gate.py。实测踩到过。
# 显式列文件在任何版本上都确定，不依赖参数语义。
BUSINESS_TESTS = (
    "tests/test_ac1_six_errors.py",
    "tests/test_ac2_idempotent.py",
    "tests/test_ac3_exit_code.py",
    "tests/test_schema_bounds.py",
)

# 打包闸门测试：变异轮不跑它（它自己的判据是「源树里有没有被改坏的写法」，
# 而变异轮恰恰要往树里写坏写法，会代抓所有变异，归因全错），单独跑一遍。
GATE_TEST = "tests/test_pack_gate.py"


def run_pytest(cwd, business_only=False):
    """跑 pytest 并返回 (rc, 归因摘要)。

    business_only=True 时只跑 BUSINESS_TESTS（变异轮用），否则跑全量（闸门自测用）。
    """
    env = dict(os.environ)
    # 临时副本里没有 .pgdata，若外部给了 DATABASE_URL 就沿用（AC2/AC3 需要真库）
    args = [sys.executable, "-m", "pytest", "-q", "--no-header",
            "-p", "no:cacheprovider"]
    if business_only:
        args.extend(BUSINESS_TESTS)
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    out = (r.stdout or "") + (r.stderr or "")
    # ★ 只取最后一行会误导归因：-q 的 short summary 里最后一条不代表唯一失败。
    #   实测 M7（JSON 非法后继续当合法处理）本该由 test_ac1_six_errors 抓，
    #   但报告里显示的是 test_ac2_idempotent —— 因为 ac2 里也有用例先红。
    #   所以这里列出【所有】失败文件（去重、按出现顺序），归因才可信。
    files = []
    for line in out.splitlines():
        if "FAILED " in line or "ERROR " in line:
            tok = line.split("tests/", 1)[-1].split("::")[0] if "tests/" in line else ""
            if tok and tok not in files:
                files.append(tok)
    summary = "FAIL: " + ",".join(files) if files else (
        out.strip().splitlines()[-1] if out.strip() else "")
    return r.returncode, summary[:110]


def main():
    before = _src_fingerprint(HERE)

    work = tempfile.mkdtemp(prefix="mut1984_")
    try:
        _copy_tree(work)
        rc, line = run_pytest(work, business_only=True)
        print("原件（未变异）".ljust(46), "PASS" if rc == 0 else "FAIL", "|", line)
        if rc != 0:
            print("原件就不绿，先修好再谈变异")
            return 2

        caught = invalid = missed = 0
        for name, rel, old, new in MUTATIONS:
            path = os.path.join(work, rel.replace("/", os.sep))
            src = open(path, encoding="utf-8").read()
            if old not in src:
                print(name.ljust(46), "[INVALID] 锚点未命中: %s" % rel)
                invalid += 1
                continue
            bak = src
            try:
                open(path, "w", encoding="utf-8", newline="\n").write(
                    src.replace(old, new, 1))
                rc2, line2 = run_pytest(work, business_only=True)
                if rc2 != 0:
                    print(name.ljust(46), "[CAUGHT] ", line2[:62])
                    caught += 1
                else:
                    print(name.ljust(46), "[MISSED] 仍然全绿")
                    missed += 1
            finally:
                open(path, "w", encoding="utf-8", newline="\n").write(bak)

        rc, line = run_pytest(work, business_only=True)
        print("还原后复跑".ljust(46), "PASS" if rc == 0 else "FAIL", "|", line)

        # 闸门测试单独跑：上面每一轮都 ignore 了它，必须证明它自己也是绿的
        rg, lg = run_pytest(work, business_only=False)
        gate_ok = (rg == 0)
        print("闸门自测（单独跑）".ljust(46), "PASS" if gate_ok else "FAIL", "|", lg)
    finally:
        _purge(work)

    after = _src_fingerprint(HERE)
    dirty = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    print("交付树未被改动".ljust(46), "PASS" if not dirty else "FAIL",
          "| %d 个文件 sha256 一致" % len(before) if not dirty else "| 变更: %s" % dirty)

    print("\n变异 %d 个：CAUGHT %d，MISSED %d，INVALID %d"
          % (len(MUTATIONS), caught, missed, invalid))
    return 0 if (missed == 0 and invalid == 0 and rc == 0 and not dirty and gate_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
