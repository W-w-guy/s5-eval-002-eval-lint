# -*- coding: utf-8 -*-
"""打包闸门的变异自测。

只断言「干净时能打包」等于没有闸门——那种断言在闸门被改成无条件放行时
照样通过。所以这里做三件事：

1) 原件通过：未注入任何变异体时，check_no_mutation_residue() 返回 ok。
2) 逐条注入：把 mutate.py 里 11 条变异体**逐个**写进临时副本的对应文件，
   断言闸门被拒绝，且报出的编号就是注入的那一条（不能只看 rc，因为
   打包可能因别的理由失败）。
3) 闸门失效自证：把 _bad_variants 替换成返回空清单（等于闸门瞎了），
   再对同一份注入变异体的树做检查，断言「检查不出来」。这一条证明
   第 2 步的检出能力确实来自闸门本身，而不是碰巧。

另外单独测 __init__.py 不被 EXCLUDE_PREFIX 误伤——这个坑踩过两次。
"""
import os
import shutil
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools import make_zip as MZ          # noqa: E402
from tools.mutate import MUTATIONS        # noqa: E402


def _purge(path):
    if not os.path.isdir(path):
        return
    for dirpath, dirnames, filenames in os.walk(path, topdown=False):
        for f in filenames:
            try:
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


@pytest.fixture()
def tree():
    """把 app/ 与 tools/ 复制到临时目录，在副本里注入变异体。

    为什么必须是副本：闸门要读源树，而这个测试要往树里写坏代码。
    直接在交付树上写，一旦断言失败导致 finally 没跑到，坏字节就留下了——
    那正是本单要防的事故本身。
    """
    work = tempfile.mkdtemp(prefix="packgate1984_")
    for d in ("app", "tools"):
        shutil.copytree(os.path.join(HERE, d), os.path.join(work, d),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    yield work
    _purge(work)


def test_clean_tree_passes(tree, monkeypatch):
    """反向对照：没注入变异体时必须通过，否则后面的「被拒绝」毫无意义。"""
    monkeypatch.setattr(MZ, "HERE", tree)
    ok, residue, _stale = MZ.check_no_mutation_residue()
    assert ok is True, "干净树被判残留：%s" % residue
    assert residue == []


@pytest.mark.parametrize("name,rel,old,new", MUTATIONS,
                         ids=[m[0].split()[0] for m in MUTATIONS])
def test_each_mutation_is_blocked(tree, monkeypatch, name, rel, old, new):
    """逐条注入：闸门必须拒绝，且必须报出这一条的编号。"""
    monkeypatch.setattr(MZ, "HERE", tree)
    path = os.path.join(tree, rel.replace("/", os.sep))
    src = open(path, encoding="utf-8").read()
    assert old in src, "锚点在副本里没命中，该条变异本身已失效：%s" % rel
    open(path, "w", encoding="utf-8", newline="\n").write(src.replace(old, new, 1))

    ok, residue, _stale = MZ.check_no_mutation_residue()
    assert ok is False, "%s 注入后闸门仍然放行" % name
    assert name in [n for n, _r in residue], \
        "闸门拒绝了但没报出这一条；实际报的是 %s" % residue


def test_gate_is_actually_the_detector(tree, monkeypatch):
    """闸门失效自证：把变体清单换成空，同一份坏树就检查不出来了。

    这一条是关键——它证明上面那 11 条「被拒绝」确实来自闸门，
    而不是因为别的检查顺手拦下。
    """
    monkeypatch.setattr(MZ, "HERE", tree)
    # 注入一条真实的变异体
    name, rel, old, new = MUTATIONS[0]
    path = os.path.join(tree, rel.replace("/", os.sep))
    src = open(path, encoding="utf-8").read()
    open(path, "w", encoding="utf-8", newline="\n").write(src.replace(old, new, 1))

    ok_normal, _r, _s = MZ.check_no_mutation_residue()
    assert ok_normal is False, "正常闸门应该拦住"

    monkeypatch.setattr(MZ, "_bad_variants", lambda: [])
    ok_blind, _r2, _s2 = MZ.check_no_mutation_residue()
    assert ok_blind is True, "闸门清单为空时本应检查不出来（若仍报错说明另有拦截，本测试失效）"


def test_init_py_not_excluded():
    """__init__.py 以下划线开头但必须进包——EXCLUDE_PREFIX 曾两次误伤它。

    判据：模拟 _walk_files 的过滤条件，对 __init__.py 与 _tmp.log 分别判定。
    """
    def keep(f):
        return not (f in MZ.EXCLUDE_FILES or
                    (f.startswith(MZ.EXCLUDE_PREFIX) and f not in MZ.KEEP_ALWAYS))
    assert keep("__init__.py") is True, "__init__.py 被排除了，买家解压会少文件"
    assert keep("_tmp.log") is False
    assert keep("_mut2.pid") is False


def test_sums_file_excludes_itself():
    """SHA256SUMS 不能把自己列进去，否则 sha256sum -c 恒报 1 条 FAIL。"""
    files = MZ._walk_files()
    assert "SHA256SUMS" not in files
    assert not [f for f in files if f.startswith("dist/")]
    assert not [f for f in files if ".pgdata" in f]

def test_all_test_files_are_registered():
    """tests/ 下每个 test_*.py 都必须登记进 mutate.py 的两份清单之一。

    为什么需要这条：变异轮改成「显式列出 BUSINESS_TESTS」后，将来新增一个
    测试文件却忘了登记，它就不会参与变异轮——变异测试看起来 11/11 全抓，
    但那个新文件里的断言其实从没在变异轮里跑过。属沉默失效。
    判据：仓内文件集合 == BUSINESS_TESTS ∪ {GATE_TEST}，多一个少一个都报。
    """
    from tools import mutate as MU
    here_tests = os.path.join(HERE, "tests")
    actual = {"tests/" + f for f in sorted(os.listdir(here_tests))
              if f.startswith("test_") and f.endswith(".py")}
    declared = set(MU.BUSINESS_TESTS) | {MU.GATE_TEST}
    missing = sorted(actual - declared)
    extra = sorted(declared - actual)
    assert not missing, "这些测试文件没登记进 mutate.py，变异轮不会跑它们：%s" % missing
    assert not extra, "mutate.py 登记了不存在的测试文件：%s" % extra
