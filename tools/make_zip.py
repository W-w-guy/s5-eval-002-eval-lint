# -*- coding: utf-8 -*-
"""打包：清理产物 -> 变异残留闸门 -> 生成 SHA256SUMS -> 打 zip。

两条硬要求：
1) **幂等**：同样的源树连打两次，zip 的 sha256 必须相同。做法是给每个
   ZipInfo 固定 date_time 与 external_attr —— 否则 zip 会带上当前时间戳，
   买家用同一份源码打出来的包和你交付的对不上，SHA256SUMS 就失去意义。
2) **闸门**：源树里出现任何「被改坏的写法」就拒绝打包（rc=2 并报编号）。
   为什么需要：变异测试要改坏代码再还原，只要进程在「已写入、未还原」之间
   被杀，坏字节就留在树里被打进包。靠"记得还原"不可靠，所以在打包这一步
   物理拦住。闸门本身也有变异测试（tests/test_pack_gate.py）。

用法：
    python tools/make_zip.py            # 打包到 dist/
    python tools/make_zip.py --check    # 只跑闸门与清理检查，不打包
"""
from __future__ import annotations
import hashlib
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(HERE, "dist")
NAME = "s5_eval_1984_eval_lint.zip"

# 进包的顶层条目（白名单，不是黑名单：宁可漏打也不要误把 .pgdata 打进去）
INCLUDE = ["app", "alembic", "data", "docs", "evals", "tests", "tools",
           "ACCEPTANCE.md", "DATA_PROVENANCE.md", "README.md",
           "alembic.ini", "pytest.ini", "requirements.txt", "verify.py"]

# 不进包也不进校验和：运行产物 / 临时文件 / 输出目录
EXCLUDE_DIRS = {".pgdata", "__pycache__", ".pytest_cache", ".hypothesis",
                "dist", ".git", ".mypy_cache", ".ruff_cache"}
EXCLUDE_FILES = {".verify.lock", "SHA256SUMS", ".DS_Store"}
# 下划线开头的是我的临时脚本/日志，不是交付物。
# ★ 但 __init__.py 会被这条误伤——它以下划线开头却是必需文件。
# 实测踩过两次（#1998、本单第一版）：漏打 __init__.py 后买家解压跑
# sha256sum -c 报 "FAILED open or read"，pytest 也 import 不起来。
EXCLUDE_PREFIX = ("_",)
KEEP_ALWAYS = {"__init__.py"}

FIXED_MTIME = (2026, 1, 1, 0, 0, 0)   # 幂等的关键：不要用 now()

# 进包但不进 SHA256SUMS 的路径前缀。
# ★ 判据是「跑一遍测试后这个文件的字节会不会变」——会变就不进。
#   docs/verify_*.log 与 docs/mutate_*.log 是交付方的运行记录，买家复跑
#   `python verify.py > docs/verify_win.log` 就会覆盖它们，届时 sha256sum -c
#   必然报这几条 FAILED，看起来像文件被篡改。实测踩过（#1997 的 ACCEPTANCE.md）。
SUMS_SKIP_PREFIX = ("docs/verify_", "docs/mutate_")


def _bad_variants():
    """从 mutate.py 的清单里取 (名称, 文件, 正确写法, 改坏后写法)。

    ★ 判残留不能只看「改坏后写法是否存在」：M5 把
      `return isinstance(v, int) and not isinstance(v, bool)` 改成
      `return isinstance(v, int)`，后者是前者的**前缀**，于是正常代码里
      它也一定存在——只看 new 会 100% 误报（第一版就这么错，实测报出
      M5/M9 两条假残留）。正确判据是「old 不在了、new 在」：
      两者同时存在 = 正常代码（old 完整保留），只有 old 消失才是被改过。
    """
    sys.path.insert(0, HERE)
    from tools.mutate import MUTATIONS
    return [(name, rel, old, new) for name, rel, old, new in MUTATIONS]


def check_no_mutation_residue():
    """源树里有没有被改坏的写法。返回 (ok, 残留列表, 锚点失效列表)。

    三种情况分开报，不能混：
      · old 在                 -> 正常
      · old 不在 且 new 在     -> 残留（真的被改坏了，拒绝打包）
      · old、new 都不在        -> 锚点失效（代码结构变了，变异本身失去意义，
                                  要修 MUTATIONS，但不阻塞打包）
    """
    residue, stale = [], []
    for name, rel, old, new in _bad_variants():
        path = os.path.join(HERE, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            stale.append((name, rel, "文件不存在"))
            continue
        src = open(path, encoding="utf-8").read()
        if old in src:
            continue
        if new in src:
            residue.append((name, rel))
        else:
            stale.append((name, rel, "old 与 new 都不在"))
    return (not residue), residue, stale


def _walk_files():
    """按白名单枚举要进包的文件（相对路径，统一用 /）。"""
    files = []
    for item in INCLUDE:
        p = os.path.join(HERE, item)
        if os.path.isfile(p):
            files.append(item)
            continue
        if not os.path.isdir(p):
            continue
        for dirpath, dirnames, filenames in os.walk(p):
            dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS)
            for f in sorted(filenames):
                if f in EXCLUDE_FILES or (f.startswith(EXCLUDE_PREFIX) and f not in KEEP_ALWAYS):
                    continue
                full = os.path.join(dirpath, f)
                files.append(os.path.relpath(full, HERE).replace(os.sep, "/"))
    return sorted(set(files))


def write_sums(files):
    """SHA256SUMS：不列自身，不列 dist/，按路径排序，LF 换行。

    ★ 校验和文件绝不能把自己列进去（sha256sum -c 会恒报 1 条 FAIL）。
    ★ 路径顺序固定，否则两次生成的文件内容不同，买家一核就 mismatch。
    """
    lines = []
    for rel in files:
        if rel.startswith(SUMS_SKIP_PREFIX):
            continue
        p = os.path.join(HERE, rel.replace("/", os.sep))
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        lines.append("%s  %s" % (h, rel))
    text = "\n".join(lines) + "\n"
    with open(os.path.join(HERE, "SHA256SUMS"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(text)
    return len(lines)


def make_zip(files):
    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, NAME)
    if os.path.exists(out):
        os.remove(out)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files + ["SHA256SUMS"]:
            p = os.path.join(HERE, rel.replace("/", os.sep))
            zi = zipfile.ZipInfo(rel, date_time=FIXED_MTIME)
            zi.external_attr = (0o644 & 0xFFFF) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, open(p, "rb").read())
    return out


def main():
    ok, residue, stale = check_no_mutation_residue()
    if not ok:
        print("拒绝打包：源树里残留了变异体，打出去就是坏交付件")
        for name, rel in residue:
            print("  - %s  (%s)" % (name, rel))
        print("先还原这些文件再打包；不要靠「记得」还原，这正是闸门存在的理由。")
        return 2
    print("[闸门] 源树无变异残留  PASS（检查 %d 条变异体）" % len(_bad_variants()))
    for name, rel, why in stale:
        print("[闸门][警告] 锚点失效：%s (%s) — %s" % (name, rel, why))

    files = _walk_files()
    n = write_sums(files)
    print("[校验和] SHA256SUMS 写出 %d 条" % n)
    if "--check" in sys.argv:
        print("[检查] 只跑闸门，未打包")
        return 0

    out = make_zip(files)
    zsize = os.path.getsize(out)
    zsha = hashlib.sha256(open(out, "rb").read()).hexdigest()
    print("[打包] %s  %d 字节（%d 个文件）" % (NAME, zsize, len(files) + 1))
    print("[打包] zip sha256 = %s" % zsha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
