# BENCHMARKS.md — #18094 实测数字（原生 PostgreSQL 16.10 + Python 3.12，全量种子 20270101）

> 所有数字来自本仓库 `verifier/*.json`、`logs/*` 的真实运行输出；未在造题机执行 Docker/make。

## 1. 判分总分（独立 verifier，62 项 / 6 组）

| 目标 | 结果 | 通过/总数 | 分组 (G/R/I/A/C/S) | verifier 耗时 | seed 耗时 | 报告 |
|---|---|---:|---|---:|---:|---|
| solution/reference（参考解） | PASS | 62/62 | G=12/12 R=12/12 I=12/12 A=14/14 C=6/6 S=6/6 | 47.1 s | 10.0 s | `verifier/report.json` |
| task/initial（空提交） | FAIL | 21/62 | G=12/12 R=2/12 I=0/12 A=0/14 C=1/6 S=6/6 | 35.5 s | 8.9 s | `verifier/starter-report.json` |
| 独立模型试做（model trial 最终工作区） | PASS | 62/62 | G=12/12 R=12/12 I=12/12 A=14/14 C=6/6 S=6/6 | 40.1 s | 9.2 s | `trial/model-trial/verifier-report.json` |

- 参考解报告逐项通过：G12/R12/I12/A14/C6/S6 = 62/62；0 失败。
- 空提交失败 41 项（设计内）：`A01, A02, A03, A04, A05, A06, A07, A08, A09, A10, A11, A12, A13, A14, C01, C02, C04, C05, C06, I01, I02, I03, I04, I05, I06, I07, I08, I09, I10, I11, I12, R01, R02, R03, R04, R05, R06, R07, R08, R10, R11`。

## 2. 延迟实测（C04/C05 证据 + logs/bench.log）

- C04（verifier 内 3 预热 + 15 采样 P95）：`p95 ms={'healthz': 16.18, 'patients_list': 78.95, 'patient_detail_audit': 82.21, 'encounter_detail': 71.4, 'labs_list': 69.61, 'fhir_patient': 64.89, 'audit_verify': 75.21}; violations=[]`
- C05（3,000 条批量合法审计链）：`bulk=3000 verify(ok=True,entries=3030) p95=194.23ms(<=800) audit_patient_plan_idx=True cleanup_ok=True`
- C02 EXPLAIN：`EXPLAIN index usage: [('patients_prefix', True), ('encounters_by_patient', True), ('diagnoses_by_encounter', True), ('meds_by_encounter', True), ('laborders_by_encounter', True), ('labresults_by_encounter', True)]`
- C06 运行时 idx_scan：`idx_scan deltas after 3 encounter-detail reads: {'encounters': 3, 'diagnoses': 3, 'medication_orders': 3, 'lab_orders': 3, 'lab_results': 3}`

### logs/bench.log（参考解，5 预热 + 30 采样）

```
bench: reference solution on native PostgreSQL 16.10 (db=emr_18094_ref0), runserver --noreload
method: per endpoint 5 warmup + 30 samples, P50/P95/max in ms, errors counted
timestamp_utc=2027-01-01T17:04:12Z
GET /api/healthz                                   p50=12.12 ms  p95=23.08 ms  max=25.31 ms  errors=0
GET /api/patients?page=1&page_size=20              p50=59.97 ms  p95=72.70 ms  max=174.65 ms  errors=0
GET /api/patients/<mrn> (detail + audit write)     p50=61.25 ms  p95=75.32 ms  max=81.86 ms  errors=0
GET /api/encounters/<no> (detail)                  p50=60.85 ms  p95=74.99 ms  max=76.61 ms  errors=0
GET /api/labs?page=1&page_size=20                  p50=60.84 ms  p95=85.35 ms  max=173.64 ms  errors=0
GET /api/fhir/Patient/<mrn>                        p50=56.57 ms  p95=69.47 ms  max=71.17 ms  errors=0
GET /api/admin/audit/verify                        p50=61.38 ms  p95=72.70 ms  max=72.96 ms  errors=0
bench: DONE
```

## 3. 判别力（9 变体：ALT 必须 PASS，S1–S8 必须 FAIL 且命中 must_fail）

| 变体 | 说明 | 期望 | 实测通过/失败 | 失败 ID（前 12 个） | 耗时 | ok |
|---|---|---|---:|---|---:|---|
| ALT | 第二套正确实现：全部视图改为手写 SQL（Django raw cursor，不用 ORM）+ 不同索引名的等价迁移 | PASS | 62/0 |  | 46.7 s | True |
| S1 | 只做第 1 轮（R1 处方安全）：无 FHIR/读取时 abnormal/终态锁定/审计/脱敏/索引 | FAIL | 31/31 | A01, A02, A03, A04, A05, A06, A07, A08, A09, A10, A11, A12 | 40.9 s | True |
| S2 | 只做第 2 轮（R2 数据互通）：FHIR Patient + 读取时 abnormal；无 R1/R3/索引 | FAIL | 32/30 | A01, A02, A03, A04, A05, A06, A07, A08, A09, A10, A11, A12 | 45.2 s | True |
| S3 | 只做第 3 轮（R3 合规审计：终态锁定+哈希链审计+列表脱敏）但不做 R1/R2 与索引迁移 | FAIL | 35/27 | C01, C02, C04, C05, C06, I01, I02, I03, I04, I05, I06, I07 | 37.2 s | True |
| S4 | 终态不锁定：finalize 接口存在但 finalized 后仍可写诊断/处方/检验 | FAIL | 59/3 | A02, A03, A04 | 44.0 s | True |
| S5 | abnormal 直接返回遗留 stored_flag（不按参考区间读取时重算） | FAIL | 56/6 | I06, I07, I08, I09, I11, I12 | 43.2 s | True |
| S6 | 审计不是哈希链：每行独立哈希、prev_hash 恒空，verify 永远返回 ok | FAIL | 55/7 | A06, A07, A09, A10, A13, A14, C05 | 43.2 s | True |
| S7 | 患者列表不脱敏：/api/patients 列表仍返回完整证件号/手机号 | FAIL | 60/2 | A11, A12 | 41.1 s | True |
| S8 | 功能全做但不加索引迁移（参考解删除 0002_perf_indexes） | FAIL | 58/4 | C01, C02, C05, C06 | 40.1 s | True |

- discrimination-report.json `ok`: **True** — discrimination: ALL OK（9 个变体全部符合期望）

## 4. 变异测试（tools/mutate_tests.py，12 个单点逻辑变异）

| 变异体 | 缺陷 | 期望失败检查 | 是否 killed | 实际失败 ID | 耗时 |
|---|---|---|---|---|---:|
| M01 | R1 过敏冲突检查被禁用 | R01 | killed | A05, R01, R02, R03, R11 | 38.1 s |
| M02 | R1 剂量上限检查被禁用 | R04 | killed | R04, R05, R11 | 37.9 s |
| M03 | R1 剂量边界 > 改成 >= | R04 | killed | R04, R05 | 37.5 s |
| M04 | R1 严重相互作用只检查一个方向（反向漏检） | R06 | killed | R06, R07 | 38.2 s |
| M05 | R1 moderate 警告不再返回 | R08 | killed | R08, R10 | 39.5 s |
| M06 | R1 相互作用跨就诊生效（未限定同一 encounter） | R09 | killed | R06, R07, R09 | 38.4 s |
| M07 | R2 FHIR gender 恒为 male | I02 | killed | I02, I03 | 39.5 s |
| M08 | R2 FHIR 姓名不拆分（family=全名, given 空） | I01 | killed | I01, I02 | 40.4 s |
| M09 | R2 abnormal 直接返回遗留 stored_flag | I06 | killed | I06, I07, I08, I09, I11, I12 | 38.7 s |
| M10 | R3 处方写入路径去掉终态锁定 | A03 | killed | A03 | 39.4 s |
| M11 | R3 审计 entry_hash 写死为 0（不计算哈希链） | A07 | killed | A07, A08, A09, A10, A13, A14, C05 | 38.5 s |
| M12 | R3 患者列表不脱敏 | A11 | killed | A11, A12 | 38.7 s |

- 汇总：**total=12 killed=12 alive=0**（ok=True）

## 5. 独立模型试做（真实 OpenCode 会话，仅题面+initial 沙箱）

| 项 | 实测 |
|---|---|
| 会话 / 模型 | `ses_d2de74da0ffesgv1c0LYSuIrcd` / `opencode-go/deepseek-v4.1-flash` max |
| 状态 / 耗时 | `succeeded` / 542.64 s |
| 消息 / parts / 工具调用 | 54 / 124 / 76 |
| Token（input/output/reasoning/cache_read） | 55393 / 28305 / 32241 / 3139840 |
| 官方 verifier 判分 | 62/62 PASS |

详见 `trial/TRIAL.md`、`trial/model-trial/`（transcript.json + manifest、process.md、changed-files.json、diff.patch、safety-scan.json）。

## 6. Golden 摘要（G02：种子数据零改动）

| 表 | 行数 | sha256 |
|---|---:|---|
| patients | 20000 | `6d15c4d2aba8c30b228cccf4cb75386ebee9a8c29ff961f7294c54dd3b36e67b` |
| encounters | 30000 | `a1221b776c57135a9d4d791778c7cb598906f036aafda665bf1393a5784a3d56` |
| diagnoses | 36000 | `7c19d434377739bc1b9539f7b37b2bd4cbbe23e79e7d3ce62a7389877ebc3825` |
| medication_orders | 30000 | `f922d9a3c3c0ae020ee16b9faff129547c9f0e9015a7b7dd1faa99d6514091c6` |
| lab_orders | 24000 | `bd984c2ed2c2e3354d9865bc49290d7359492c2685f0eafe37a8e655f3d53ab6` |
| lab_results | 20000 | `ece2ec78019a2b47699317d77d43f3ab91882f16e190ae938e5675f9784f5850` |
| allergies | 7000 | `2d3e2f931cfec08c19080883a84e7d3ad5086bf75f4293fc0850af9202068640` |
| drug_allergy_map | 5 | `3d329b773a501a7f238b29f266257e9dac03d07dfcc8b87bd17440e3dda3e06d` |
| drug_interactions | 6 | `b8f6872e1fcd7c179631ded87e1579589973b2f122fa6b75164a7f1b4ed208e5` |
| drug_dose_limits | 10 | `c87cca55ac073395350ac12e99fe52cf5b1a196f0a6948f28745369193f02476` |
| audit_entries | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |

## 7. 环境

- 原生 PostgreSQL 16.10（127.0.0.1:54330，user postgres trust）+ Python 3.12（venv312；Django 5.2.20 / psycopg 3.3.11）；无 Docker/make。
- seed 全量 COPY：约 8.6–9.4 s；`manage.py test tests.legacy`：20 tests，约 0.07 s；数据库约 33 MB。
- verifier 每个目标使用一次性库 `emr_v18094_<pid>_<rand>` 与临时工作区副本，结束后强制 DROP + 删除临时目录。

