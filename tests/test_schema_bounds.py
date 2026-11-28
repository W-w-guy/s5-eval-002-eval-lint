# -*- coding: utf-8 -*-
"""边界与 schema 约束（属于工单「3–8 条」「weight 1–3」「scorer 枚举」的明文要求）。

这一组专门补齐「数据里没有该分支」的盲区：
如果没有超上限的夹具，把点数上限从 8 改成 99 也不会有任何测试变红，
等于上限这条规则从来没被验证过。变异 M2/M5/M10 就是靠这里被抓到的。
"""
import os
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDGE = os.path.join(HERE, "data", "fixtures", "edge")

CASES = [
    ("points_too_many", "E003_POINTS", "不得超过"),
    ("weight_boolean", "E002_FIELD", "不接受布尔"),
    ("weight_out_of_range", "E002_FIELD", "1~3"),
    ("scorer_invalid", "E007_SUITE", "scorer"),
    ("suite_missing_key", "E007_SUITE", "缺少必填键"),
]


def test_edge_fixtures_all_present():
    assert len(CASES) == 5
    missing = [n for n, _, _ in CASES if not os.path.isdir(os.path.join(EDGE, n))]
    assert not missing, "边界夹具缺失：%s" % missing


@pytest.mark.parametrize("name,code,keyword", CASES)
def test_edge_case_reported(name, code, keyword):
    from app.cmd.eval_lint import lint_suite
    errors, _ = lint_suite(os.path.join(EDGE, name, "suite-demo"))
    hit = [(c, m) for _r, ln, c, m in errors if c == code]
    assert hit, "%s 未报出 %s，实际 %s" % (name, code, sorted({c for _, _, c, _ in errors}))
    assert any(keyword in m for _c, m in hit), "错误信息未提到 %s：%s" % (keyword, hit)


def test_points_bounds_are_exactly_3_to_8():
    """上下限都必须真的卡住：2 条报、9 条报、3 条与 8 条不报。"""
    from app.case_validator import validate_case
    base = {
        "case_key": "bound-check", "input": {"messages": [{"role": "user", "content": "虚构"}]},
        "context": {}, "tags": ["会员问询"], "difficulty": "easy", "weight": 1,
    }
    def pts(n):
        return [{"id": "p%d" % i, "text": "t", "must": False, "match": "semantic"} for i in range(n)]

    e2 = validate_case({**base, "expected_points": pts(2)}, tags_whitelist={"会员问询"})
    assert any("不得少于 3" in m for _p, m in e2), e2

    e3 = validate_case({**base, "expected_points": pts(3)}, tags_whitelist={"会员问询"})
    assert not any("要点数" in m for _p, m in e3), e3

    e8 = validate_case({**base, "expected_points": pts(8)}, tags_whitelist={"会员问询"})
    assert not any("要点数" in m for _p, m in e8), e8

    e9 = validate_case({**base, "expected_points": pts(9)}, tags_whitelist={"会员问询"})
    assert any("不得超过 8" in m for _p, m in e9), e9


def test_weight_bounds_and_type():
    """weight 必须拒绝布尔（True 是 int 子类，极易被放过）、字符串、越界值。"""
    from app.case_validator import validate_case
    base = {
        "case_key": "w-check", "input": {"messages": [{"role": "user", "content": "虚构"}]},
        "context": {}, "tags": ["会员问询"], "difficulty": "easy",
        "expected_points": [{"id": "p%d" % i, "text": "t", "must": False, "match": "semantic"}
                            for i in range(3)],
    }
    for bad, hint in [(True, "布尔"), ("2", "整数"), (0, "1~3"), (4, "1~3"), (None, "整数")]:
        e = validate_case({**base, "weight": bad}, tags_whitelist={"会员问询"})
        assert any(hint in m for _p, m in e), "weight=%r 未被正确拒绝：%s" % (bad, e)
    for ok in (1, 2, 3):
        e = validate_case({**base, "weight": ok}, tags_whitelist={"会员问询"})
        assert not [m for _p, m in e if "weight" in _p or "weight" in m], "weight=%r 被误拒：%s" % (ok, e)


def test_scorer_enum_enforced():
    """scorer 只允许 points/exact/f1，其他值必须报。"""
    from app.cmd.eval_lint import validate_suite_yaml
    import tempfile
    body = ("suite_key: suite-demo\ntool: t\nversion: 1\ndescription: d\n"
            "pass_threshold: 0.8\nscorer: %s\n")
    for bad in ("unknown_scorer", "f2", ""):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False,
                                         encoding="utf-8", newline="\n") as f:
            f.write(body % bad)
            p = f.name
        try:
            ok, msg, _ln = validate_suite_yaml(p)
            assert not ok, "scorer=%r 应被拒" % bad
        finally:
            os.unlink(p)
    for good in ("points", "exact", "f1"):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False,
                                         encoding="utf-8", newline="\n") as f:
            f.write(body % good)
            p = f.name
        try:
            ok, msg, _ln = validate_suite_yaml(p)
            assert ok, "scorer=%r 应通过，实际：%s" % (good, msg)
        finally:
            os.unlink(p)
