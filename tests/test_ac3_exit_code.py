# -*- coding: utf-8 -*-
"""AC3：合法夹具 eval-lint 退出码为 0，非法夹具退出码非 0。

直接跑命令行取真实退出码（不是调函数返回值），因为买家跑的就是命令。
"""
import os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(HERE, "data", "fixtures")


def run_lint(path):
    # -X utf8 保证子进程用 UTF-8 输出，父进程按 utf-8 解码
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "app.cmd.eval_lint", path],
                       cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def test_valid_fixture_exit_code_zero():
    rc, out = run_lint(os.path.join(FIX, "valid"))
    assert rc == 0, "合法夹具应返回 0，实际 %d\n%s" % (rc, out[-600:])


@pytest.mark.parametrize("name", [
    "json_broken", "missing_field", "points_too_few",
    "duplicate_key", "tag_not_whitelisted", "context_file_missing",
])
def test_invalid_fixture_exit_code_nonzero(name):
    rc, out = run_lint(os.path.join(FIX, "invalid", name))
    assert rc != 0, "非法夹具 %s 应返回非 0，实际 0" % name


def test_invalid_output_contains_file_and_lineno():
    """错误输出必须形如 `路径:行号: 错误码 说明`，否则买家无法定位。"""
    rc, out = run_lint(os.path.join(FIX, "invalid", "points_too_few"))
    assert rc != 0
    lines = [l for l in out.splitlines() if ": E00" in l]
    assert lines, "输出里没有带错误码的行：%s" % out[-400:]
    assert any("cases.jsonl:" in l for l in lines), lines
    # 至少一行能解析出正整数行号
    import re
    nums = [int(m.group(1)) for m in
            (re.match(r"^.*?:(\d+): E\d{3}_", l) for l in lines) if m]
    assert nums and all(n > 0 for n in nums), "行号解析失败：%s" % lines


def test_missing_path_exit_code_two():
    """路径不存在属于「输入问题」，与「校验不通过」区分开，返回 2。"""
    rc, out = run_lint(os.path.join(HERE, "data", "no-such-dir"))
    assert rc == 2, "路径不存在应返回 2，实际 %d\n%s" % (rc, out[-300:])
