# 评测用例 JSONL 格式规范与 eval-lint / eval-sync

S5-EVAL-002。定义 `cases.jsonl` 与 `suite.yaml` 的格式，并提供两个命令：
`eval-lint` 校验（错误带文件名与行号）、`eval-sync` 幂等同步到 EVAL-001 的表。

## 目录

| 路径 | 作用 |
|---|---|
| `evals/case.schema.json` | 单条用例的 JSON Schema（draft 2020-12） |
| `evals/suite.schema.json` | suite.yaml 的 JSON Schema |
| `evals/tags.whitelist.json` | tags 白名单（新增 tag 须先改这里） |
| `evals/suite.template.yaml` | `suite.yaml` 模板：六个必填键 + 每键的填写要点 |
| `evals/suites/suite-demo/` | 一套可直接跑的示例套件（suite.yaml + cases.jsonl + context/） |
| `app/case_validator.py` | 字段级校验器（自己实现，输出可定位的字段路径） |
| `app/cmd/eval_lint.py` | `eval-lint` 命令 |
| `app/cmd/eval_sync.py` | `eval-sync` 命令 |
| `app/db.py` | EVAL-001 两表 ORM + 数据库接入 |
| `app/schema.py` | 建表唯一入口：重置 schema + 跑 alembic 迁移 |
| `alembic/versions/0001_eval_tables.py` | eval_suite / eval_case 迁移 |
| `data/fixtures/valid/` | 合法夹具（3 条用例） |
| `data/fixtures/invalid/` | 六类错误夹具，各一个目录 |
| `data/fixtures/edge/` | 边界夹具（超上限、weight 布尔/越界、scorer 非法、suite 缺键） |
| `tests/` | 34 项 pytest，按 AC 分文件 |
| `tools/mutate.py` | 变异自测，11 处改坏必须全被抓到；只在临时副本里改，交付树只读 |
| `verify.py` | 一条命令复跑全部 |

## 复跑

```bash
pip install -r requirements.txt
python verify.py --require-pg          # 全量（含变异，约 3 分钟）
python verify.py --require-pg --fast   # 跳过变异（约 30 秒）
```

**不要并发跑 verify。** 它会 `DROP SCHEMA public CASCADE` 再跑迁移，
两个实例同时跑会互相把对方的表删掉（表现是 AC0 连库失败或计数对不上）。
`verify.py` 已内置 `.verify.lock`，检测到并发会直接 ABORT 并返回 3。

有现成 PostgreSQL 时：`DATABASE_URL=postgresql://user:pass@host:5432/db python verify.py`

## 两个命令

```bash
# 校验：输出形如 `路径:行号: 错误码 说明`；有错返回 1，路径不存在返回 2，全通过返回 0
python -m app.cmd.eval_lint evals/suites
python -m app.cmd.eval_lint data/fixtures/invalid/points_too_few

# 同步：先跑 lint，不通过就拒绝写库；返回 0 成功
python -m app.cmd.eval_sync evals/suites
python -m app.cmd.eval_sync --dry-run evals/suites
```

输出示例：

```
evals/suites/suite-demo/cases.jsonl:3: E003_POINTS expected_points 要点数不得少于 3 条，实际 2 条
FAIL 1 个错误（共检查 3 条用例）
```

## 六类错误码

| 错误码 | 含义 |
|---|---|
| `E001_JSON` | 该行不是合法 JSON |
| `E002_FIELD` | 缺必填字段 / 字段类型或取值不合法 |
| `E003_POINTS` | 要点数不在 3~8 之间 |
| `E004_DUPKEY` | case_key 在套件内重复（会指出首次出现的行号） |
| `E005_TAG` | tag 不在白名单 |
| `E006_CTXFILE` | context 里 `<key>_path` 引用的文件不存在 |
| `E007_SUITE` | suite.yaml 缺键、version/pass_threshold/scorer 不合法 |

## 格式要点

- `case_key`：kebab-case，套件内唯一
- `input`：`{messages: [{role, content}]}`，role ∈ system/user/assistant
- `expected_points`：**3~8 条**，每条 `{id, text, must, match}`；
  `match` ∈ keyword/semantic/exact_field，`keyword` 必须带非空 `keywords`，
  `exact_field` 必须带 `target_field`（金额类要点一律用它）
- `forbidden_points`：不得出现的内容（他人联系方式、未授权知识、金额承诺）
- `tags`：必须全部来自 `evals/tags.whitelist.json`
- `difficulty` ∈ easy/medium/hard；`weight` ∈ **1~3 的整数**（不接受 `True`）
- `context` 里形如 `<key>_path` 的字符串按**仓库根**解析，不按 cwd——
  否则同一份文件在不同目录跑会得到不同结论

## eval-sync 的幂等性

三重保证：

1. **物理约束**：`eval_case` 上 `(suite_id, case_key)` 唯一（部分索引，只约束 `deleted_at IS NULL`）
2. **逻辑判定**：按 `content_hash` 比对，内容没变就跳过（`跳过(内容未变) N`）
3. **版本隔离**：同一 `suite_key` 换 `version` 建新 suite 行，旧版本用例不受影响

实测连跑三次：第一次新增 3 条，第二、三次都是「新增 0 / 跳过 3」，库里始终 3 行。
改一条用例的内容后再同步，是「更新 1 / 新增 0」，行数不变。

## 变异自测怎么跑，以及为什么它不改你的交付树

`python tools/mutate.py` 会跑 12 轮 pytest：第 1 轮用未改动的代码（必须全绿），
接着 11 轮各改坏一处规则（必须变红），最后再跑一轮确认还原后仍全绿。

**所有改动都发生在系统临时目录里的副本中**，`app/` 一行都不动。
最后会打印一行 `交付树未被改动  PASS | N 个文件 sha256 一致`——这是把
「记得还原」换成「从来没改过」。原因很实际：旧版是原地改源文件再在
`finally` 里还原，一旦进程在「已写入变异体、尚未还原」之间被杀（超时、
Ctrl-C、断电），坏字节就留在包里；再跑变异时它读到的「原件」本身是坏的，
于是本机永远全绿，而买家拿到的包里躺着一行 `if False:`。本单实测踩过。

## 一个常见的坑

`alembic.ini` 必须**纯 ASCII**。Alembic 用系统 locale 读这个文件，
zh-CN Windows 是 GBK，里面写中文注释会在跑任何迁移之前就 `UnicodeDecodeError`。

## 环境

Windows 11 / Python 3.11.7 + PostgreSQL 16.2（pgserver 内嵌）；
Ubuntu 24 / Python 3.12.3 + PostgreSQL 16.2。两侧 `verify.py` 均全 PASS。
