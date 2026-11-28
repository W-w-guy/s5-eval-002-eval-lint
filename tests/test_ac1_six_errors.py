# -*- coding: utf-8 -*-
"""AC1：6 类错误各有夹具且被 eval-lint 报出行号。

关键判据是「行号」——只断言「有报错」等于没测；夹具里的错误都被刻意
放在第 2 行（或第 1 行），断言必须对上具体行号。
"""
import pytest
from app.cmd.eval_lint import lint_suite


def test_six_fixtures_exist(six, invalid_dir):
    """6 个夹具目录必须存在，且每个都是合法套件结构（有 suite.yaml 与 cases.jsonl）。"""
    import os
    assert len(six) == 6
    missing = []
    for name, _code in six:
        sd = os.path.join(invalid_dir, name, "suite-demo")
        for f in ("suite.yaml", "cases.jsonl"):
            if not os.path.exists(os.path.join(sd, f)):
                missing.append("%s/%s" % (name, f))
    assert not missing, "夹具缺失：%s" % missing


@pytest.mark.parametrize("name,code", [
    ("json_broken", "E001_JSON"),
    ("missing_field", "E002_FIELD"),
    ("points_too_few", "E003_POINTS"),
    ("duplicate_key", "E004_DUPKEY"),
    ("tag_not_whitelisted", "E005_TAG"),
    ("context_file_missing", "E006_CTXFILE"),
])
def test_each_error_class_reported_with_lineno(invalid_dir, name, code):
    """每一类错误都必须被报出，且必须带 >0 的行号（行号=0 表示定位失败）。"""
    sd = "%s/%s/suite-demo" % (invalid_dir, name)
    errors, _stats = lint_suite(sd)
    hit = [(rel, ln, c, msg) for rel, ln, c, msg in errors if c == code]
    assert hit, "未报出 %s；实际报的是 %s" % (code, sorted({c for _, _, c, _ in errors}))
    for rel, ln, _c, msg in hit:
        assert ln > 0, "%s 报了但行号为 0（无法定位）" % code
        assert rel.endswith("cases.jsonl"), "错误应指向 cases.jsonl，实际 %s" % rel


def test_only_the_intended_error_is_reported(invalid_dir):
    """每个夹具只应报它要测的那一类，避免「顺手报了别的」掩盖真实断言。

    这条很重要：如果每类夹具都顺带报一堆 E002，那么「该类错误被报出」
    这条断言即使检测逻辑坏了也可能成立。
    """
    expect = {
        "json_broken": {"E001_JSON"},
        "missing_field": {"E002_FIELD"},
        "points_too_few": {"E003_POINTS"},
        "duplicate_key": {"E004_DUPKEY"},
        "tag_not_whitelisted": {"E005_TAG"},
        "context_file_missing": {"E006_CTXFILE"},
    }
    offenders = {}
    for name, want in expect.items():
        errors, _ = lint_suite("%s/%s/suite-demo" % (invalid_dir, name))
        got = {c for _, _, c, _ in errors}
        if got != want:
            offenders[name] = {"want": sorted(want), "got": sorted(got)}
    assert not offenders, "夹具报了额外/缺失的错误码：%s" % offenders


def test_lineno_points_at_the_bad_line(invalid_dir):
    """行号必须指向真正出错的那一行：把坏行位置与报错行号对上。"""
    # json_broken：第 1 行是好的，第 2 行是坏 JSON
    errors, _ = lint_suite("%s/json_broken/suite-demo" % invalid_dir)
    lines = [ln for _, ln, c, _ in errors if c == "E001_JSON"]
    assert lines == [2], "JSON 非法应报第 2 行，实际 %s" % lines

    # points_too_few：只有 2 条要点的用例在第 1 行
    errors, _ = lint_suite("%s/points_too_few/suite-demo" % invalid_dir)
    lines = [ln for _, ln, c, _ in errors if c == "E003_POINTS"]
    assert lines == [1], "要点不足应报第 1 行，实际 %s" % lines

    # duplicate_key：第 2 行与第 1 行同 key，应报第 2 行并指出首次出现行
    errors, _ = lint_suite("%s/duplicate_key/suite-demo" % invalid_dir)
    hit = [(ln, msg) for _, ln, c, msg in errors if c == "E004_DUPKEY"]
    assert len(hit) == 1, hit
    assert hit[0][0] == 2, "重复 key 应报后出现的第 2 行，实际 %s" % hit[0][0]
    assert "第 1 行" in hit[0][1], "错误信息应指出首次出现的位置：%s" % hit[0][1]


def test_valid_fixture_has_no_error(valid_dir):
    errors, stats = lint_suite(valid_dir)
    assert errors == [], errors
    assert stats["cases"] == 3
    assert stats["suites"] == 1
