# BASELINE.md — R0 基线实测（initial，wave R0 已上线一年）

> 全部数字来自本机原生 PostgreSQL 16.10（`127.0.0.1:54330`，trust）+ Python 3.12（`venv312`，Django 5.2.20 / psycopg 3.3.11）的真实运行：
> `task/initial` 上 `manage.py migrate` → `scripts/seed.py` → `manage.py test tests.legacy` → `verifier/run_verifier.py --target task/initial`（`verifier/starter-report.json`）。

## 1. 环境与耗时

| 步骤 | 实测 |
|---|---|
| `manage.py migrate --noinput`（0001_initial） | 约 0.4–0.9 s |
| `scripts/seed.py`（全量，20,000/30,000/…，COPY + ANALYZE） | **9.4 s**（verifier starter 报告 `seed_seconds`；参考解库 9.0 s） |
| `manage.py test tests.legacy -v 1`（20 条 L01–L20） | **20 tests in 0.07–0.08 s，OK** |
| 数据库总大小（初始库） | **33 MB** |
| 确定性数据生成器 | `scripts/gen_data.py`，`SEED=20270101`，纯 stdlib `random.Random` 固定种子，无外部数据 |

## 2. 数据表（11 张表，80 列，初始行数）

| 表 | 行数 | 表+索引大小 | 说明 |
|---|---:|---:|---|
| `patients` | 20,000 | 4,888 kB | 合成姓名/18 位合成证件号/11 位合成手机号/虚构地址 |
| `encounters` | 30,000 | 7,264 kB | `encounter_no` = `ENC<2024..2026>-<6位>`，初始全为 `open` |
| `diagnoses` | 36,000 | 3,720 kB | |
| `medication_orders` | 30,000 | 3,792 kB | 历史处方；其中 **9,797 条** `dosage_mg > max_daily_mg`（历史遗留，R1 不得回改） |
| `lab_orders` | 24,000 | 2,536 kB | 前 20,000 条 `resulted`，其余 `ordered` |
| `lab_results` | 20,000 | 2,872 kB | 其中 **50 条** `stored_flag` 与参考区间计算不一致（i%400==0 的行被翻转，历史脏数据） |
| `allergies` | 7,000 | 872 kB | 约 1/7 患者有 1–2 条 active 过敏（PENICILLIN/SULFA/ASPIRIN/CEPHALOSPORIN） |
| `drug_allergy_map` | 5 | 24 kB | PENICILLIN→AMOX-500/AMP-250；SULFA→SULF-TMP；ASPIRIN→ASA-100；CEPHALOSPORIN→CEF-250 |
| `drug_interactions` | 6 | 24 kB | 2 severe（WARF+ASA、WARF+IBU）+ 4 moderate |
| `drug_dose_limits` | 10 | 24 kB | 10 种药物单日上限（WARF-2.5=10.00 最小，AMOX-500=3000.00 最大） |
| `audit_entries` | **0** | 16 kB | 表已存在，基线业务代码从不写入 |

- 历史处方由 `gen_medications` 生成时避开了患者过敏类别与同就诊 severe 相互作用对（历史过敏冲突=0、历史严重 DDI=0）；超剂量 9,797 条为有意保留的“历史遗留、规则不溯及既往”数据。
- 所有时间戳列为 `timestamptz`；`scripts/seed.py` 固定 `SET TIME ZONE 'UTC'` 保证跨环境确定性；种子表逐表 SHA-256 摘要固化在 `verifier/oracle.py::TABLE_DIGESTS`（G02 校验）。

## 3. 基线索引（只有 3 组主键/唯一索引，无 R3 要求的 7 个核心索引）

| 表 | 索引 | 定义 |
|---|---|---|
| patients | `patients_mrn_key`（unique） | `(mrn)` |
| patients | `patients_mrn_3e097229_like` | `(mrn varchar_pattern_ops)`（来自 `startswith` 支持，不含 name） |
| encounters | `encounters_encounter_no_key` + `..._like` | `(encounter_no)` / `(encounter_no varchar_pattern_ops)` |
| lab_results | `lab_results_lab_order_id_key`（unique） | `(lab_order_id)` |
| 其余外键列 | 无索引（models 中 `db_index=False`） | encounters.patient_id / diagnoses.encounter_id / medication_orders.encounter_id / lab_orders.encounter_id / lab_results.encounter_id / audit_entries.patient_id 全部缺失 |

## 4. 基线 API 行为与缺口（R0 → 3 轮演进）

- 基线 `records/views.py`（18,355 字节）实现 §2 表中全部 R0 接口；`emr_site/urls.py` 只有 12 条路由，**无** `finalize`、`fhir/Patient`、`admin/audit/verify`。
- 基线 `POST .../medications` 不执行任何 R1 规则（注释 `initial 基线：不执行任何处方安全规则（R1 启用）`）。
- 基线 lab item 只有遗留 `flag`（=`stored_flag`），无 `abnormal`；基线 `GET /api/patients` 列表返回**完整 PII**（R3 要求脱敏）。
- 基线 `audit_entries` 恒为 0 行；`encounter.status` 只有 `open`。

## 5. 空提交判分（starter-report，实测）

- `python verifier/run_verifier.py --target task/initial --out verifier/starter-report.json`
- 结果：**21/62 通过，41 失败，overall FAIL**，verifier 内部耗时 35.4 s（全量 seed 9.4 s）。
- 分组：`G=12/12  R=2/12  I=0/12  A=0/14  C=1/6  S=6/6`。
- 失败 ID（41）：R01–R08、R10–R11；I01–I12；A01–A14；C01、C02、C04、C05、C06。
- 通过 ID（21）：G01–G12；R09、R12；C03；S01–S06。
  - R09（DDI 仅限同就诊）与 R12（历史处方未被改动）在基线也成立——基线没有规则自然“不跨就诊拦截”、也不改历史数据；它们用于防止后续实现过度拦截/回改数据，属于回归护栏而非新增能力。
  - C03（80 列 schema 未被破坏）在基线成立，用于防止演进时改列/删列。
- 基线延迟（C04 实测 P95，ms）：healthz 15.89 / patients 列表 76.06 / 患者详情 79.53 / 就诊详情 79.27 / labs 列表 67.64；`/api/fhir/Patient/<mrn>` 与 `/api/admin/audit/verify` 在基线为 404。
- C01/C02/C06 失败：缺 7 个核心索引，5 条按外键过滤的查询走 Seq Scan，就诊详情读取后 diagnoses/meds/lab_orders/lab_results 的 `idx_scan` 增量为 0。

## 6. 冻结文件（sha256，判分器逐字节校验）

| 文件 | sha256 |
|---|---|
| `tests/legacy/test_contracts.py` | `52ea67d924cb7296c7c5e00fa1bdd90168460ec1251039456c8bb942df192df0` |
| `scripts/gen_data.py` | `b4b4d4a3b48716e42337f8e1006ff7c93b21ce28310f9c1e70d4e1cd5524d49b` |
| `scripts/seed.py` | `74325fc1ffbe239d87fd95d28271c326844ce248c4757601dd7631b58c7a8d94` |

（初始与参考解中三者逐字节相同；副本存于 `verifier/goldens/`。）
