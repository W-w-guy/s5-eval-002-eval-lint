# -*- coding: utf-8 -*-
"""eval-sync：把 evals/suites/{suite_key}/ 幂等同步到 EVAL-001 的表。

幂等的三重保证（缺一不可，任一条坏了都会被 pytest 抓出来）：
  1) 物理约束：eval_case 上 (suite_id, case_key) 唯一，重复插入直接被数据库拒绝；
  2) 逻辑判定：先按 content_hash 比对，内容没变就跳过（不计入 written）；
  3) 版本隔离：同一 suite_key 换 version 会建新的 suite 行，旧版本用例不受影响。

退出码：0 成功；1 输入不合法（先跑 eval-lint）；2 数据库不可用。
"""
from __future__ import annotations
import argparse, hashlib, io, json, os, sys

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

from sqlalchemy import select
from app.db import SessionLocal, EvalSuiteRow, EvalCaseRow
from app.cmd.eval_lint import lint_suite, validate_suite_yaml, _expand_suite_dirs

import uuid

ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")


def _hash(obj):
    """用例内容指纹：键排序后序列化，保证同一内容哈希稳定。"""
    blob = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def parse_suite_yaml(path):
    out = {}
    with io.open(path, encoding="utf-8") as f:
        for line in f:
            s = line.split("#", 1)[0].rstrip("\n")
            if not s.strip() or ":" not in s:
                continue
            k, v = s.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def read_cases(path):
    rows = []
    with io.open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                rows.append((lineno, json.loads(line)))
            except json.JSONDecodeError:
                raise SystemExit("eval-sync 拒绝非法 JSONL：%s 第 %d 行，请先跑 eval-lint" % (path, lineno))
    return rows


def sync_suite(suite_dir, dry=False):
    """返回统计 dict。重复执行时 written 必须为 0。"""
    errors, _stats = lint_suite(suite_dir)
    if errors:
        for rel, ln, code, msg in errors:
            print("%s:%d: %s %s" % (rel, ln, code, msg))
        raise SystemExit("eval-sync 拒绝同步：套件未通过 eval-lint（%d 个错误）" % len(errors))

    y = parse_suite_yaml(os.path.join(suite_dir, "suite.yaml"))
    rows = read_cases(os.path.join(suite_dir, "cases.jsonl"))
    s = SessionLocal()
    st = {"suite_key": y["suite_key"], "version": int(y["version"]),
          "cases_in_file": len(rows), "written": 0, "updated": 0,
          "skipped_same_hash": 0, "suite_created": False}
    try:
        suite = s.execute(select(EvalSuiteRow).where(
            EvalSuiteRow.org_id == ORG_ID,
            EvalSuiteRow.suite_key == y["suite_key"],
            EvalSuiteRow.version == int(y["version"]),
            EvalSuiteRow.deleted_at.is_(None))).scalars().first()
        if suite is None:
            suite = EvalSuiteRow(
                id=uuid.uuid4(), org_id=ORG_ID, site_id=SITE_ID,
                suite_key=y["suite_key"], tool=y["tool"],
                version=int(y["version"]), description=y["description"],
                pass_threshold=int(round(float(y["pass_threshold"]) * 10000)),
                scorer=y["scorer"])
            if not dry:
                s.add(suite); s.flush()
            st["suite_created"] = True
        if dry:
            st["written"] = len(rows)
            return st

        existing = {}
        if suite.id is not None:
            for r in s.execute(select(EvalCaseRow).where(
                    EvalCaseRow.suite_id == suite.id,
                    EvalCaseRow.deleted_at.is_(None))).scalars():
                existing[r.case_key] = r

        for _lineno, obj in rows:
            h = _hash(obj)
            cur = existing.get(obj["case_key"])
            if cur is None:
                s.add(EvalCaseRow(
                    id=uuid.uuid4(), org_id=ORG_ID, site_id=SITE_ID,
                    suite_id=suite.id, case_key=obj["case_key"],
                    input=obj["input"], context=obj.get("context") or {},
                    expected_points=obj["expected_points"],
                    forbidden_points=obj.get("forbidden_points") or [],
                    reference_output=obj.get("reference_output"),
                    tags=obj["tags"], difficulty=obj["difficulty"],
                    weight=obj["weight"], content_hash=h))
                st["written"] += 1
            elif cur.content_hash == h:
                # 内容没变：幂等的核心分支，必须跳过而不是重写
                st["skipped_same_hash"] += 1
            else:
                cur.input = obj["input"]
                cur.context = obj.get("context") or {}
                cur.expected_points = obj["expected_points"]
                cur.forbidden_points = obj.get("forbidden_points") or []
                cur.reference_output = obj.get("reference_output")
                cur.tags = obj["tags"]
                cur.difficulty = obj["difficulty"]
                cur.weight = obj["weight"]
                cur.content_hash = h
                st["updated"] += 1
        s.commit()
        return st
    finally:
        s.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="eval-sync")
    ap.add_argument("paths", nargs="*", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    paths = a.paths or [os.path.join(HERE, "evals", "suites")]
    rc = 0
    for p in paths:
        dirs = _expand_suite_dirs(p)
        if dirs is None:
            raise SystemExit("eval-sync: 路径不存在 %s" % p)
        if not dirs:
            print("%s: 没有找到套件目录" % p)
            continue
        for sd in dirs:
            st = sync_suite(sd, dry=a.dry_run)
            print("suite=%s v%d | 文件内 %d 条 | 新增 %d | 更新 %d | 跳过(内容未变) %d%s"
                  % (st["suite_key"], st["version"], st["cases_in_file"],
                     st["written"], st["updated"], st["skipped_same_hash"],
                     " [dry-run]" if a.dry_run else ""))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
