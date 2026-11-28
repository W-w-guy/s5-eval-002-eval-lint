# -*- coding: utf-8 -*-
"""一键复跑：真 PG -> 迁移升降级 -> 三条 AC 分项 -> 边界 -> 全量 -> 变异 -> CLI 退出码。

用法：
    python verify.py                # 全量（自动起内嵌 PostgreSQL）
    python verify.py --require-pg   # 连不上真库即判 FAIL（严格模式）
    python verify.py --fast         # 跳过变异自测（约省 2~3 分钟），其余照跑
    DATABASE_URL=postgresql://... python verify.py   # 接外部 PG

退出码 0 表示全过。
"""
from __future__ import annotations
import os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PASS = FAIL = SKIP = 0
FAILED = []

PYTEST_BASE = [sys.executable, "-m", "pytest", "-v", "--no-header",
               "-p", "no:cacheprovider", "-o", "addopts="]


def rec(ok, name, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("[PASS] %s%s" % (name, ("  " + detail) if detail else ""))
    else:
        FAIL += 1
        FAILED.append(name)
        print("[FAIL] %s%s" % (name, ("  " + detail) if detail else ""))


def skip(name, why):
    global SKIP
    SKIP += 1
    print("[SKIP] %s  %s" % (name, why))


def run(args, **kw):
    r = subprocess.run(args, cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", **kw)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def count_passed(out):
    r"""数 PASSED 行，不解析汇总行。

    两个坑：包内 pytest.ini 有 addopts=-q，再传 -q 就是双重静默，输出全是
    进度点、没有汇总行，正则取总数会拿到 0（看起来像一条都没跑）；
    pytest 9 下 -q 的汇总行格式也不稳定。故统一 -o addopts= + -v + 数 PASSED。
    """
    return len(re.findall(r"\bPASSED\b", out))


def pytest_file(rel, label):
    rc, out = run(PYTEST_BASE + [rel])
    n = count_passed(out)
    rec(rc == 0 and n > 0, label, "%d passed" % n)


def ensure_db():
    url = os.environ.get("DATABASE_URL")
    if url:
        return url, "env:DATABASE_URL"
    try:
        import pgserver
    except ImportError:
        return None, "缺少 pgserver"
    d = os.path.join(HERE, ".pgdata")
    srv = pgserver.get_server(os.path.abspath(d))
    return srv.get_uri(), "pgserver 内嵌"


def _acquire_run_lock():
    """防止两个人/两个终端同时跑 verify。

    为什么会互相打断：verify 会 DROP SCHEMA public CASCADE 再跑迁移，
    两个实例并发时后一个会把前一个刚建好的表删掉——表现是 AC0 连库失败
    或 AC2 计数对不上，看起来像代码问题，实际是并发。实测踩过。
    做法：在同目录建 .verify.lock（含 pid），进程退出时删掉；
    发现锁里记录的 pid 还活着就拒绝启动。
    """
    import atexit
    lock = os.path.join(HERE, ".verify.lock")
    if os.path.exists(lock):
        try:
            old_pid = int(open(lock).read().strip() or 0)
        except Exception:
            old_pid = 0
        if old_pid:
            alive = False
            try:
                import subprocess as _sp
                out = _sp.run(["tasklist", "/FI", "PID eq %d" % old_pid, "/FO", "CSV"],
                              capture_output=True, text=True, errors="replace").stdout
                alive = str(old_pid) in out
            except Exception:
                pass
            if alive:
                print("[ABORT] 已有一个 verify 在跑（pid=%d）。\n"
                      "        verify 会 DROP SCHEMA 再建表，并发跑会互相打断。\n"
                      "        等它跑完，或确认它卡死后删掉 %s 再试。" % (old_pid, lock))
                return None
        try:
            os.remove(lock)
        except Exception:
            pass
    with open(lock, "w") as f:
        f.write(str(os.getpid()))
    atexit.register(lambda: os.path.exists(lock) and os.remove(lock))
    return lock


def main():
    if _acquire_run_lock() is None:
        return 3
    require_pg = "--require-pg" in sys.argv
    url, how = ensure_db()
    if url is None:
        if require_pg:
            rec(False, "AC0 数据库可用", how)
            return 2
        skip("AC0 数据库可用", how)
        return 0
    os.environ["DATABASE_URL"] = url
    print("[INFO] 数据库来源：%s" % how)

    rc, out = run([sys.executable, "-c",
                   "import os,sqlalchemy as sa;"
                   "e=sa.create_engine(os.environ['DATABASE_URL'].replace('postgresql://','postgresql+psycopg2://'));"
                   "print('server_version='+e.connect().execute(sa.text('SHOW server_version')).scalar())"])
    rec(rc == 0 and "server_version=16" in out, "AC0 连的是真 PostgreSQL", out.strip()[:80])

    # 迁移升降级：都要回读库，不只看退出码
    rc, out = run([sys.executable, "-c",
                   "from app.schema import reset_and_migrate;reset_and_migrate();print('ok')"])
    rec(rc == 0, "AC0.1 alembic upgrade head", (out.strip().splitlines() or [""])[-1][:80])

    rc, out = run([sys.executable, "-c",
                   "import os,sqlalchemy as sa;"
                   "e=sa.create_engine(os.environ['DATABASE_URL'].replace('postgresql://','postgresql+psycopg2://'));"
                   "c=e.connect();"
                   "print(','.join(x[0] for x in c.execute(sa.text('select version_num from alembic_version'))));"
                   "t=sorted(r[0] for r in c.execute(sa.text(\"select tablename from pg_tables where schemaname='public'\")));"
                   "print('TABLES='+'|'.join(t))"])
    ver_line = [l for l in out.splitlines() if l.strip() and "TABLES=" not in l]
    tab_line = [l for l in out.splitlines() if l.startswith("TABLES=")]
    rec(rc == 0 and ver_line and ver_line[0].strip(),
        "AC0.2 alembic_version 已落库", (ver_line[0] if ver_line else "")[:40])
    rec(bool(tab_line) and "eval_case" in tab_line[0] and "eval_suite" in tab_line[0],
        "AC0.3 迁移建出两表", (tab_line[0] if tab_line else "")[:70])

    # 三条 AC 分项
    pytest_file("tests/test_ac1_six_errors.py", "AC1 六类错误各带行号")
    pytest_file("tests/test_ac2_idempotent.py", "AC2 重复 eval-sync 不产生重复用例")
    pytest_file("tests/test_ac3_exit_code.py", "AC3 合法 rc=0 / 非法 rc≠0")
    pytest_file("tests/test_schema_bounds.py", "AC4 边界：要点 3~8、weight 1~3、scorer 枚举")
    pytest_file("tests/test_pack_gate.py", "AC7 打包闸门（变异残留/__init__/校验和自身）")

    # 全量
    rc, out = run(PYTEST_BASE)
    n = count_passed(out)
    rec(rc == 0 and n >= 49, "AC5 全量测试", "%d passed（期望 ≥49）" % n)

    # 迁移回滚
    rc, out = run([sys.executable, "-c",
                   "import os\nfrom alembic import command\n"
                   "from app.schema import _cfg\nfrom app.db import get_engine\n"
                   "get_engine()\ncommand.downgrade(_cfg(), '-1')\nprint('downgrade ok')"])
    rec(rc == 0, "AC0.4 alembic downgrade -1", (out.strip().splitlines() or [""])[-1][:60])
    rc, out = run([sys.executable, "-c",
                   "import os,sqlalchemy as sa;"
                   "e=sa.create_engine(os.environ['DATABASE_URL'].replace('postgresql://','postgresql+psycopg2://'));"
                   "t=sorted(r[0] for r in e.connect().execute(sa.text(\"select tablename from pg_tables where schemaname='public'\")));"
                   "print('|'.join(t))"])
    gone = "eval_case" not in out
    rec(rc == 0 and gone, "AC0.5 回滚后表已删除", out.strip()[:70])

    # 变异：默认跑；加 --fast 可跳过（11 轮 × 34 项大约 2~3 分钟，
    # 只想冒烟验证环境时没必要每次等）
    if "--fast" in sys.argv:
        skip("AC6 变异自测", "按 --fast 跳过（改动代码后必须单独跑 python tools/mutate.py）")
    else:
        rc, out = run([sys.executable, "tools/mutate.py"])
        m = re.search(r"CAUGHT (\d+)，MISSED (\d+)，INVALID (\d+)", out)
        if m:
            rec(rc == 0 and m.group(2) == "0" and m.group(3) == "0", "AC6 变异自测",
                "CAUGHT %s / MISSED %s / INVALID %s" % m.groups())
        else:
            rec(False, "AC6 变异自测", (out.strip().splitlines() or [""])[-1][:70])

    print("\nSUMMARY %d/%d PASS | SKIP %d（未真跑，不计入通过）"
          % (PASS, PASS + FAIL, SKIP))
    if FAILED:
        print("FAILED: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
