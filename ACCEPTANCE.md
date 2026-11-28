# 验收证据

逐条对应工单三条验收标准，给出可复核命令与真实输出原文。所有输出均为实际运行结果。

【验收证据（四元组）】

AC1 原文：6 类错误（缺字段、要点少于 3 条、case_key 重复、tag 不在白名单、context 文件不存在、JSON 非法）各有夹具且被 eval-lint 报出行号
判定方式：每类错误一个独立夹具目录，从同一条合法用例改坏一处得到（一次只坏一处，否则别类错误会把真断言掩盖）。逐类断言：①该类错误码被报出；②行号 > 0；③错误指向 cases.jsonl。另加两条硬断言：每个夹具只允许报它自己那一类码（多报即失败）、行号必须精确对上坏行位置（JSON 非法报第 2 行、要点不足报第 1 行、重复 key 报第 2 行并指出首次出现在第 1 行）。
复核命令：python -m pytest tests/test_ac1_six_errors.py -v
实际输出原文：10 passed（六类错误码 E001_JSON / E002_FIELD / E003_POINTS / E004_DUPKEY / E005_TAG / E006_CTXFILE 各 1 条断言全部 PASSED）

AC2 原文：同一版本重复执行 eval-sync 不产生重复用例（pytest 通过）
判定方式：对真实 PostgreSQL 16.2 连跑三次，每次都回读数据库计数（不只看命令返回 0）：第一次应新增 3 条、库里 3 行；第二、三次必须「新增 0 / 跳过(内容未变) 3」且行数不变。另验：改一条用例内容后同步是「更新 1 / 新增 0」且行数不变；非法套件必须被拒绝且不写入任何行；库里 case_key 不得重复。幂等由物理约束（suite_id+case_key 部分唯一索引）+ 内容哈希比对 + 版本隔离三重保证。
复核命令：python -m pytest tests/test_ac2_idempotent.py -v
实际输出原文：6 passed（实测三次输出：第一次「新增 3」，第二次与第三次均「新增 0 | 跳过(内容未变) 3」，库里始终 3 行；改内容后「更新 1 / 新增 0」，行数仍 3）

AC3 原文：合法夹具 eval-lint 退出码为 0，非法夹具退出码非 0
判定方式：直接跑命令行取真实退出码（不是调函数返回值），因为买家跑的就是命令。合法夹具断言 rc==0；六个非法夹具逐个断言 rc!=0；路径不存在断言 rc==2（与「校验不通过」区分）；错误输出必须能解析出「路径:行号: 错误码」三段。
复核命令：python -m pytest tests/test_ac3_exit_code.py -v
实际输出原文：9 passed（合法 rc=0；json_broken / missing_field / points_too_few / duplicate_key / tag_not_whitelisted / context_file_missing 六个夹具 rc 均为 1；data/no-such-dir rc=2）

AC4 原文（本单范围明文要求，非编号 AC）：expected_points 3–8 条、weight 1–3、scorer 枚举、context 引用的文件存在、tags 来自白名单
判定方式：边界夹具逐个验证（9 条要点报错、weight=True 报错、weight=5 报错、scorer=unknown_scorer 报错、suite.yaml 缺键报错）；另写参数化断言卡死边界：2 条报、3 条过、8 条过、9 条报；weight 拒绝 True/"2"/0/4/None、接受 1/2/3；scorer 拒绝非枚举值、接受 points/exact/f1。
复核命令：python -m pytest tests/test_schema_bounds.py -v
实际输出原文：9 passed（points 边界 2 报 3 过 8 过 9 报；weight 拒 True 拒 "2" 拒 0 拒 4 拒 None，接受 1/2/3；scorer 接受 points/exact/f1，拒绝 unknown_scorer）

AC5 原文（交付物清单要求）：正反例夹具、pytest 测试、README 格式说明
判定方式：夹具与测试数按目录清点并跑全量；README 必须能被 grep 到每一个格式键。
复核命令：python -m pytest -v --no-header -p no:cacheprovider -o addopts=
实际输出原文：50 passed（分项之和 = 全量：AC1 10 + AC2 6 + AC3 9 + AC4 9 + AC7 16 = 50）

AC6 原文（交付质量要求）：变异测试——把规则改坏后断言必须变红
判定方式：11 处关键规则逐个改坏，每轮跑全量 pytest，必须变红；改坏后如果任何测试都没红，说明断言没咬住。三类结果分开计：CAUGHT（抓到）/ MISSED（仍全绿）/ INVALID（锚点没命中，等于该变异没生效）。判据是 MISSED=0 且 INVALID=0。
复核命令：python tools/mutate.py
实际输出原文：变异 11 个：CAUGHT 11，MISSED 0，INVALID 0（M1 下限 3→1 → FAIL test_ac1_six_errors.py,test_ac2_idempotent.py…；M2 上限 8→99 → FAIL test_schema_bounds.py；M3 tag 白名单 → FAIL test_ac1_six_errors.py,test_ac3_exit_code.py；M4 context 存在 → FAIL test_ac1_six_errors.py,test_ac3_exit_code.py；M5 weight 布尔 → FAIL test_schema_bounds.py；M6 case_key 重复 → FAIL test_ac1_six_errors.py,test_ac3_exit_code.py；M7 JSON 非法继续 → FAIL test_ac1_six_errors.py；M8 幂等失效 → FAIL test_ac2_idempotent.py；M9 漏更新 weight → FAIL test_ac2_idempotent.py；M10 scorer 不校验 → FAIL test_schema_bounds.py；M11 非法套件入库 → FAIL test_ac2_idempotent.py）

AC7 原文（交付质量要求）：变异测试不能把坏代码留在交付件里
判定方式：变异只在系统临时目录的副本里做，交付树全程只读；跑完比对交付树 app/*.py 的 sha256 与开跑前是否一致。另在打包环节设闸门：源树里出现任何「被改坏的写法」就拒绝打包（rc=2 并报编号），闸门自身另有 16 项变异测试（含「闸门失效则检不出」的自证）。
复核命令：python -m pytest tests/test_pack_gate.py -v ; python tools/make_zip.py
实际输出原文：16 passed；交付树未被改动 PASS | 7 个文件 sha256 一致。打包闸门输出「[闸门] 源树无变异残留 PASS（检查 11 条变异体）」

【迁移与真库】

本单交付的 eval-sync 要落到 EVAL-001 的两张表，因此用真 PostgreSQL 验证，不是内存替身。

复核命令：python verify.py --require-pg
实际输出原文：
[INFO] 数据库来源：env:DATABASE_URL
[PASS] AC0 连的是真 PostgreSQL  server_version=16.2
[PASS] AC0.1 alembic upgrade head  ok
[PASS] AC0.2 alembic_version 已落库  0001_eval_tables
[PASS] AC0.3 迁移建出两表  TABLES=alembic_version|eval_case|eval_suite
[PASS] AC0.4 alembic downgrade -1  downgrade ok
[PASS] AC0.5 回滚后表已删除  alembic_version
[PASS] AC6 变异自测  CAUGHT 11 / MISSED 0 / INVALID 0

SUMMARY 13/13 PASS | SKIP 0（未真跑，不计入通过）

回滚后只剩 alembic_version 一张表，说明 downgrade 真的把两张业务表删掉了，不是只看命令退出码。

【三个踩过并修掉的坑】
【跨平台踩到的两个真实差异（都修了）】

1. **pytest 的 `--ignore` 在 7.4.4 上不生效，在 9.1.1 上生效。** 变异轮要排除
   打包闸门测试（它的判据是「源树里有没有被改坏的写法」，而变异轮恰恰要往树里
   写坏写法，会代抓所有变异、归因全错）。第一版用 `--ignore=tests/test_pack_gate.py`：
   Windows（pytest 9.1.1）归因干净，Ubuntu（pytest 7.4.4）每条变异都带
   test_pack_gate.py——**同一个参数两个版本行为不同**。改用绝对路径仍无效，
   最后改成**显式列出要跑的文件**（BUSINESS_TESTS），任何版本都确定。
   配套加了 test_all_test_files_are_registered：tests/ 下每个 test_*.py 必须
   登记进清单，否则它不会参与变异轮，是沉默失效。

2. **`__init__.py` 以下划线开头，被「排除 _ 开头文件」的规则误伤**（第二次踩）。
   漏打后买家解压跑 sha256sum -c 报 FAILED open or read，pytest 也 import 不起来。
   已加 KEEP_ALWAYS 例外并写进测试。


1. **变异测试必须只改副本，不能改交付树。** 旧版是原地改源文件再在 finally 里还原，只要进程在「已写入变异体、尚未还原」之间被杀（超时、Ctrl-C、断电），坏字节就留在交付件里被打进 zip；更坏的是后续再跑变异时它读到的「原件」本身是坏的，于是本机永远全绿，而买家拿到的包里躺着一行 `if False:`。现在判据不是「记得还原」，而是「从来没改过」——跑完比对源树 sha256。另加打包闸门物理拦截。
2. **闸门判残留不能只看「改坏后的写法在不在」。** M5 把 `return isinstance(v, int) and not isinstance(v, bool)` 改成 `return isinstance(v, int)`，后者是前者的前缀，正常代码里它必然存在——第一版闸门因此 100% 误报（实测报出 M5/M9 两条假残留）。正确判据是「old 不在了、new 在」。
3. **`__init__.py` 以下划线开头，会被「排除 _ 开头文件」的规则误伤。** 漏打后买家解压跑 `sha256sum -c` 报 `FAILED open or read`，pytest 也 import 不起来。已加 KEEP_ALWAYS 例外并写进测试。

【并发限制】

verify.py 会 DROP SCHEMA public CASCADE 再跑迁移，**不能并发运行**。
已内置 .verify.lock：检测到另一个 verify 的 pid 仍存活会直接 ABORT 并返回 3。

【校验和】

SHA256SUMS 共 61 条，不列自身，不列 dist/、.pgdata、__pycache__。
**docs/verify_*.log 与 docs/mutate_*.log 进包但不进校验和**——它们是交付方的
运行记录，买家复跑时若把输出重定向到同名文件就会改写它们，列进校验和必然报
FAILED、看起来像文件被篡改。判据：跑一遍测试后字节会变的文件，不纳入校验和。
在解压目录执行 sha256sum -c SHA256SUMS 应 61 条全 OK、无 FAILED。

【跨平台实测】

同一份 zip 在两个平台各解压到**全新目录**跑一遍，两侧结论完全一致。

平台一 · Windows 11 / Python 3.11.7 / pytest 9.1.1 / PostgreSQL 16.2
  python verify.py --require-pg
  实际输出原文（docs/verify_win.log）：
  [PASS] AC0 连的是真 PostgreSQL  server_version=16.2
  [PASS] AC1 六类错误各带行号  10 passed
  [PASS] AC2 重复 eval-sync 不产生重复用例  6 passed
  [PASS] AC3 合法 rc=0 / 非法 rc≠0  9 passed
  [PASS] AC4 边界：要点 3~8、weight 1~3、scorer 枚举  9 passed
  [PASS] AC7 打包闸门  16 passed
  [PASS] AC5 全量测试  50 passed（期望 ≥50）
  [PASS] AC0.4 alembic downgrade -1  downgrade ok
  [PASS] AC0.5 回滚后表已删除  alembic_version
  [PASS] AC6 变异自测  CAUGHT 11 / MISSED 0 / INVALID 0
  SUMMARY 13/13 PASS | SKIP 0（未真跑，不计入通过）

平台二 · Ubuntu 22.04 / Python 3.12.3 / pytest 7.4.4 / PostgreSQL 16.2（pgserver 内嵌）
  python3 verify.py --require-pg
  实际输出原文（docs/verify_ubuntu.log，sha256 00ec8f46cfa68c01e6f7c27ed8a6c74da565714ed653b8975ef43acdecfb0e67）：
  [PASS] AC0 连的是真 PostgreSQL  server_version=16.2
  [PASS] AC1 六类错误各带行号  10 passed
  [PASS] AC2 重复 eval-sync 不产生重复用例  6 passed
  [PASS] AC3 合法 rc=0 / 非法 rc≠0  9 passed
  [PASS] AC4 边界：要点 3~8、weight 1~3、scorer 枚举  9 passed
  [PASS] AC7 打包闸门  16 passed
  [PASS] AC5 全量测试  50 passed（期望 ≥50）
  [PASS] AC0.4 alembic downgrade -1  downgrade ok
  [PASS] AC0.5 回滚后表已删除  alembic_version
  [PASS] AC6 变异自测  CAUGHT 11 / MISSED 0 / INVALID 0
  SUMMARY 13/13 PASS | SKIP 0（未真跑，不计入通过）

两侧逐项对照：13 项 check 名与结论完全相同，分项测试数 10/6/9/9/16/50 完全相同，
变异 CAUGHT/MISSED/INVALID 均为 11/0/0。变异归因的文件名也一致
（如 M7 两侧都只指向 test_ac1_six_errors.py、M8/M9/M11 两侧都只指向
test_ac2_idempotent.py），说明不是「碰巧都红」而是同一批断言在起作用。
两侧 SUMS 均 61 条全 OK、无 FAILED。
