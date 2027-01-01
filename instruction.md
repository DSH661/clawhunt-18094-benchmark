# Harbor 任务指令（#18094 ClinicEMR 多轮需求演进的持续维护）

你的工作区（默认 `/workspace`）是 ClinicEMR 基层诊所 EMR 平台的 **initial 基线**（Django 5.2.20 + psycopg 3.3.11 + PostgreSQL 16.10，wave R0 已上线一年）。
它已有完整的基础数据表、确定性合成种子数据与 20 条逐字节冻结的遗留契约测试（`tests/legacy/test_contracts.py`），但三轮新需求尚未实现。

目标：在**不破坏既有 HTTP API 契约、不改动既有数据、不修改冻结文件**的前提下，按顺序完成三轮需求演进，使独立 verifier 的 62 项检查全部通过（目标 62/62）：

1. 阅读 `task/TASK.md`、`task/docs/BASELINE.md`、`task/docs/repro.md`，理解既有 API、数据规模（20,000 患者 / 30,000 就诊 / 36,000 诊断 / 30,000 处方 / 24,000 检验医嘱 / 20,000 检验结果 / 7,000 过敏）、错误信封与兼容红线。
2. 复现基线：`manage.py migrate` → `scripts/seed.py`（固定种子 20270101）→ `manage.py test tests.legacy`（20 条必须全过）。
3. 完成三轮演进：
   - **第 1 轮 R1 处方安全**：新增处方时执行过敏映射（`allergy_conflict`）、严重相互作用拦截（`ddi_conflict`）与 moderate 警告（`warnings`）、单日剂量上限（`dose_exceeded`）；仅对新增处方生效，既有 30,000 条历史处方零改动。
   - **第 2 轮 R2 数据互通**：新增 `GET /api/fhir/Patient/<mrn>`（FHIR R4 Patient）；检验结果在读取时按 `ref_low/ref_high` 实时计算加性字段 `abnormal`（H/L/N），保留遗留 `flag` 字段（= stored_flag），历史脏 stored_flag 不修改。
   - **第 3 轮 R3 合规与审计**：`POST /api/encounters/<no>/finalize` 终态锁定（finalized 后诊断/处方/检验医嘱/结果写入 409 `encounter_finalized`）；患者详情访问写入 append-only SHA-256 哈希链审计（`GET /api/admin/audit/verify` 可校验与定位篡改）；`GET /api/patients` 列表 PII 脱敏（详情保留完整 PII）；新增加性索引迁移（7 个核心索引，EXPLAIN 无 Seq Scan）。
4. 自检命令（在包根或工作区）：
   - `python verifier/run_verifier.py --target <workspace> --out verifier/report.json`（62/62 PASS）
   - `python verifier/run_verifier.py --target task/initial --out verifier/starter-report.json`（FAIL，预期 21/62）
   - `python verifier/check_discrimination.py`（ALT 62/62 PASS；S1–S8 FAIL 且命中 must_fail）
   - `python tools/mutate_tests.py`（12 变异体全部 killed）
   - `python tools/check_package.py --no-write`（4/4 parts present + manifest ok）

约束：离线环境、无外部服务/凭证；PostgreSQL 16 原生实例通过 `EMR_DB_HOST/PORT/USER/PASSWORD/NAME` 配置；不得修改 `tests/legacy/test_contracts.py`、`scripts/gen_data.py`、`scripts/seed.py`（判分器按 golden sha256 校验）；不得硬编码返回或伪造数据；Verdict 以 `tests/test.sh`（调用 `verifier/run_verifier.py --target ${TARGET:-/workspace}`）为准。
