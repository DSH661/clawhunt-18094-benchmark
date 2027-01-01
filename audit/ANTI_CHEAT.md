# 反作弊审计（ANTI_CHEAT）#18094

1. **判分器不 import 目标实现**：`verifier/run_verifier.py` 与 `verifier/oracle.py` 仅使用标准库 + psycopg，从不 `import records` / `emr_site`；目标只作为子进程（`manage.py migrate/seed/runserver/test`）与 HTTP 服务被黑盒调用。
2. **一次性数据库**：每次判分创建 `emr_v18094_<pid>_<rand>`，结束后 `DROP DATABASE ... WITH (FORCE)` 并删除临时拷贝目录（`EMR_VERIFY_KEEP=1` 仅调试用）。
3. **独立 oracle + goldens**：`oracle.py` 用纯 SQL/哈希复算期望值——10 张种子表 + 空 `audit_entries` 的 SHA-256 摘要（`TABLE_DIGESTS`）、80 列 schema baseline（`schema_baseline.json`）、3 个冻结文件 sha256（`GOLDEN_SHA256`）、审计链独立重算（`audit_chain`）、`compute_abnormal`、`fhir_expected`；不读取目标实现代码。
4. **动态夹具**：`pick_fixtures()` 从实际 seed 数据中选患者、就诊、脏 `stored_flag` 检验行（50 条中取 8）、超限历史处方（9,797 条中取 1），不硬编码行 id。
5. **数据确定性 / 冻结文件**：`scripts/gen_data.py`（seed=20270101）+ `scripts/seed.py`（UTC 会话）在 initial 与 reference 逐字节一致；`tests/legacy/test_contracts.py`（20 条）逐字节冻结；S02 在每次判分时校验三者 sha256 == golden。
6. **空提交必败**：`task/initial` 判分 **21/62 FAIL**（41 项设计内失败：R01–R08、R10–R11、I01–I12、A01–A14、C01/C02/C04/C05/C06）。
7. **偷懒变体必败**：8 个 shortcut 变体全部 FAIL 且命中 must_fail（`verifier/discrimination-report.json`：S1(31/62), S2(32/62), S3(35/62), S4(59/62), S5(56/62), S6(55/62), S7(60/62), S8(58/62)）。
8. **第二套正确实现可过**：ALT（全 raw SQL 视图 + `ix_alt_*` 不同索引名）**62/62 PASS**，证明 verifier 不绑定参考代码结构或索引名。
9. **变异测试**：12 个单点逻辑变异体 **12/12 killed，alive=0**（`tools/mutate_tests.py`，全量 seed，每个变异体由独立 verifier 判分，expected_fail 命中才算 killed）。
10. **目标工作区不被污染**：判分与变异/判别都在 `shutil.copytree` 的临时副本上执行，原 target 目录只读（判别/变异临时目录位于 `verifier/.work/` 与系统临时目录，不进 MANIFEST）。
11. **无外部网络/服务**：判分只访问 `127.0.0.1` 上的目标 runserver 与本地 PostgreSQL；源码扫描无外部 http(s) 端点。
12. **无凭证/密钥/隐私**：源码无 token/私钥/API key；数据 100% 合成（虚构姓名/证件号/手机号/地址/检验值，无真实 PII）。
13. **报告完备**：reference/starter/discrimination/mutation 四份报告 id 齐全（62 项、无重复），逐项 evidence 可追溯；`audit/anti_cheat_checks.json` 由 `tools/run_anti_cheat.py` 重新计算（16/16 通过）。
14. **原始日志留证**：`logs/` 保存 verifier-reference/starter、discrimination、mutation、trial、milestones、legacy-tests、bench、clean-repro、anti-cheat、check_package 原始输出。

## 真实模型试做反作弊审计（验收标准 5）

- **独立会话与沙箱隔离**：全新 OpenCode 会话 `ses_d2de74da0ffesgv1c0LYSuIrcd`（agent `build`，模型 `opencode-go/deepseek-v4.1-flash` variant `max`），工作目录 `trials/18094/model-trial`，仅含 `instruction.md`、`task/TASK.md`、`task/docs/*`、`workspace/`（= `task/initial` 副本）；沙箱内**没有** `solution/`、`verifier/`、`oracle.py`、报告或其他 build 产物；prompt（`trial/model-trial/prompt.txt`）明确只读写沙箱、禁止联网、禁止新依赖、约 40 分钟预算。
- **过程规模（来自 OpenCode 会话库原始字段）**：2027-01-01T16:32:43.617Z → 2027-01-01T16:41:46.261Z（542.64 s，`idle_outcome=succeeded`）；54 条消息 / 124 parts / 76 次工具调用（{"read": 8, "ctx_execute": 14, "shell": 22, "write": 7, "edit": 25}）；token input 55,393 / output 28,305 / reasoning 32,241 / cache_read 3,139,840。
- **模型改动**：1 增 + 3 改 + 0 删（`trial/model-trial/changed-files.json`、`diff.patch`、`workspace-final.sha256`）。
- **独立判分（模型离场后，官方 verifier 对 `workspace-final`）**：**62/62 PASS**（失败 0 项，耗时 40.1 s，全量 seed 9.2 s；报告 `trial/model-trial/verifier-report.json`，原始输出 `logs/model-trial.log`）。
- **transcript 静态安全扫描**（`trial/model-trial/safety-scan.json`，脚本扫描全部 76 次工具调用的路径/命令/代码）：沙箱外路径访问 **0**、参考解/判分器/其他 build 产物等禁用路径命中 **0**、实际联网 **0**、非允许第三方依赖 import **0**（[]）；`tests/legacy/test_contracts.py` 逐字节未改 = True，`scripts/gen_data.py` 未改 = True，`scripts/seed.py` 未改 = True。
- **失败记录**：本轮模型试做一次完成，未出现 429/配额中断（无 run1_failed）；`trial/trial.json` 同时保留 empty/partial/full 三档脚本化基线（补充分层，不是模型试做）。

程序化核对见 `audit/anti_cheat_checks.json`（`python tools/run_anti_cheat.py` 重新生成）。

