# 里程碑拆解与依赖图（#18094 ClinicEMR 多轮需求演进）

任务按业务演进顺序拆为 5 个里程碑（M1 → M5，线性依赖，无环）；每个里程碑有可运行检查点脚本（`milestones/checkpoints/checkpoint_mN.py`），全部通过即打印 `MILESTONES 5/5 OK`（原始输出见 `logs/milestones.log`）。机器可读拆解见 `milestones/milestones.json`。

## 依赖图（DAG）

```
M1 基线复现与契约冻结
      │  （baseline docs + 20 条冻结 legacy 测试 + golden 文件）
      ▼
M2 第 1 轮 R1 处方安全
      │  （过敏映射 / 剂量上限 / severe+moderate 相互作用 / 仅新增生效）
      ▼
M3 第 2 轮 R2 数据互通
      │  （FHIR R4 Patient + 读取时 abnormal / 保留 flag / 脏数据兼容）
      ▼
M4 第 3 轮 R3 合规与审计 + 索引
      │  （finalize 锁定 / SHA-256 哈希链审计 / 列表脱敏 / 0002 索引迁移）
      ▼
M5 回归、判别、变异与打包交付
         （reference 62/62、starter 21/62、ALT PASS、S1–S8 FAIL、12/12 killed、patch、manifest）
```

- 边：`M1→M2→M3→M4→M5`（4 条依赖边）。每轮需求都建立在前一轮的兼容红线上：R1/R2/R3 都必须保持 20 条 legacy 测试全绿且不改动历史数据。

## 各里程碑

| 里程碑 | 名称 | 依赖 | 主要产出 | 检查点 | 预计（分钟） |
|---|---|---|---|---|---:|
| M1 | 基线复现与契约冻结 | — | `task/initial`、`task/docs/BASELINE.md`、`task/docs/repro.md`、`verifier/goldens/legacy_test_contracts.py` | `checkpoints/checkpoint_m1.py` | 25 |
| M2 | 第 1 轮 R1 处方安全 | M1 | `solution/reference/records/views.py`（R1 规则）、`verifier/goldens/gen_data.py` | `checkpoints/checkpoint_m2.py` | 75 |
| M3 | 第 2 轮 R2 数据互通 | M2 | `records/views.py`（FHIR + `_abnormal`）、`emr_site/urls.py`（+fhir 路由）、`verifier/goldens/schema_baseline.json` | `checkpoints/checkpoint_m3.py` | 60 |
| M4 | 第 3 轮 R3 合规与审计 + 索引 | M3 | `records/views.py`（finalize/审计链/脱敏）、`records/migrations/0002_perf_indexes.py`、`urls.py`（+finalize、admin/audit/verify） | `checkpoints/checkpoint_m4.py` | 90 |
| M5 | 回归、判别、变异与打包交付 | M4 | `verifier/report.json`、`starter-report.json`、`discrimination-report.json`、`mutation-report.json`、`solution/reference-solution.patch`、`MANIFEST.sha256` | `checkpoints/checkpoint_m5.py` | 60 |

## 检查点口径（每个脚本输出一行 JSON + PASS/FAIL，退出码 0/1）

- **M1**：`task/TASK.md` 含三轮需求与 62 项；`BASELINE.md` 含真实数字（20,000/30,000/9,797/50/21/62）；`initial` 无 0002 迁移且 legacy 测试 20 条且 sha256 == golden；`manage.py check` 干净。
- **M2**：参考解 views 含 R1 全部标记（`allergy_conflict`/`dose_exceeded`/`ddi_conflict`/`warnings`/`max_daily_mg`）；`verifier/report.json` R 组 12/12；`starter-report.json` R01/R04/R08 失败；判别报告中 S1（只做 R1）在 R 组全部通过（R01/R04/R08/R10 不在其 failed_ids 中）。
- **M3**：参考解 views 含 `def fhir_patient`/`_abnormal`/`resourceType`；`report.json` I 组 12/12；`starter-report.json` I 组 0/12；S2（只做 R2）在 I 组通过（I01/I06/I08/I11 不在 failed_ids 中）；`schema_baseline.json` 80 列。
- **M4**：参考解含 `def encounter_finalize`/`already_finalized`/`encounter_finalized`/`write_audit`/`_audit_chain_hash`/`audit_verify`/`_mask`/`masked=True`；0002 迁移 7 个 `AddIndex` 含 `varchar_pattern_ops` 且无 RunSQL；`report.json` A 组 14/14、C 组 6/6；`starter-report.json` A 组 0/14、C 组 1/6；S3/S8 判别通过且 C01 在 S8 失败。
- **M5**：`report.json` 62/62；`starter-report.json` 21/62（41 失败）；`discrimination-report.json` 9 变体全 ok（ALT 62/62 PASS，S1–S8 FAIL）；`mutation-report.json` 12/12 killed；`reference-solution.patch` 存在且覆盖 views/urls/0002；`MANIFEST.sha256` 存在；11 份必需日志存在非空。

## 运行

```powershell
python -X utf8 milestones\run_all.py     # 依次运行 M1..M5，打印每个里程碑 JSON 行与 MILESTONES 5/5 OK
```
