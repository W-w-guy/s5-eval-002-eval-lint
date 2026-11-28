# -*- coding: utf-8 -*-
"""AC2：同一版本重复执行 eval-sync 不产生重复用例。

判据不能只看「命令返回 0」——必须回读数据库计数，并且要知道
第二次执行时 written 必须为 0（不是「也成功」而是「没新增」）。
"""
import os, subprocess, sys
import pytest
from sqlalchemy import func, select

from app.db import SessionLocal, EvalCaseRow, EvalSuiteRow, get_engine
from app.schema import reset_and_migrate

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(HERE, "data", "fixtures")


@pytest.fixture(scope="module", autouse=True)
def db():
    """整轮测试前重置 schema 并跑迁移——测的是迁移建出来的表，不是 ORM 声明。"""
    eng = get_engine()
    reset_and_migrate(eng)
    yield eng


def run_sync(path=None):
    args = [sys.executable, "-X", "utf8", "-m", "app.cmd.eval_sync"]
    if path:
        args.append(path)
    r = subprocess.run(args, cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def counts():
    s = SessionLocal()
    try:
        return (s.execute(select(func.count()).select_from(EvalSuiteRow)).scalar(),
                s.execute(select(func.count()).select_from(EvalCaseRow)).scalar())
    finally:
        s.close()


def test_first_sync_writes_three_cases():
    ent = os.path.join(FIX, "valid")
    rc, out = run_sync(ent)
    assert rc == 0, out[-600:]
    n_suite, n_case = counts()
    assert n_case == 3, "首次同步应有 3 条用例，实际 %d" % n_case
    assert n_suite == 1, "首次同步应有 1 个套件，实际 %d" % n_suite
    assert "新增 3" in out, "输出应写明新增 3 条：%s" % out


def test_second_sync_writes_nothing():
    """幂等的核心：第二次执行 written 必须为 0，且库里计数不变。"""
    ent = os.path.join(FIX, "valid")
    before = counts()
    rc, out = run_sync(ent)
    assert rc == 0, out[-600:]
    after = counts()
    assert after == before, "重复同步改变了行数：%s -> %s" % (before, after)
    assert "新增 0" in out, "第二次应新增 0 条：%s" % out
    assert "跳过(内容未变) 3" in out, "第二次应跳过 3 条：%s" % out


def test_third_sync_still_idempotent():
    """连跑三次仍不产生重复——防止「第二次刚好跳过、第三次又插入」的怪实现。"""
    ent = os.path.join(FIX, "valid")
    before = counts()
    for _ in range(2):
        rc, out = run_sync(ent)
        assert rc == 0, out[-400:]
    assert counts() == before, "多次同步改变了行数"


def test_case_keys_unique_in_db():
    """物理层再验一次：库里 case_key 不得重复。"""
    s = SessionLocal()
    try:
        keys = [r.case_key for r in s.execute(select(EvalCaseRow)).scalars()]
        assert len(keys) == len(set(keys)), "库里存在重复 case_key：%s" % keys
        assert sorted(keys) == ["activity-signup-basic",
                                "points-deduction-explain",
                                "refund-amount-exact"], keys
    finally:
        s.close()


def test_content_change_updates_instead_of_duplicating(tmp_path):
    """内容改了应「更新」而不是「再插一条」——这是幂等与去重的分界。"""
    import json, shutil
    src = os.path.join(FIX, "valid", "suite-demo")
    dst = tmp_path / "suite-demo"
    shutil.copytree(src, dst)
    lines = [json.loads(l) for l in
             (dst / "cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    lines[0]["weight"] = 2          # 改一个字段
    (dst / "cases.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n",
        encoding="utf-8", newline="\n")

    before = counts()
    rc, out = run_sync(str(dst))
    assert rc == 0, out[-500:]
    after = counts()
    assert after == before, "改内容不应改变行数：%s -> %s" % (before, after)
    assert "更新 1" in out, "应更新 1 条：%s" % out
    assert "新增 0" in out, "不应新增：%s" % out

    s = SessionLocal()
    try:
        row = s.execute(select(EvalCaseRow).where(
            EvalCaseRow.case_key == lines[0]["case_key"])).scalars().first()
        assert row.weight == 2, "更新没落库"
    finally:
        s.close()


def test_sync_rejects_invalid_suite(invalid_dir):
    """非法套件必须被 eval-sync 拒绝，不能把坏数据写进库。"""
    ent = os.path.join(FIX, "invalid", "points_too_few")
    before = counts()
    rc, out = run_sync(ent)
    assert rc != 0, "非法套件应被拒绝，实际 rc=0：%s" % out[-300:]
    assert counts() == before, "非法套件不应写入任何行"
