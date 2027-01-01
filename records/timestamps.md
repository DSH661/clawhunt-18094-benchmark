# 时间戳记录（timestamps）

> 每个阶段的 `completed_at` 取自对应产出文件的真实 mtime（UTC）；verifier 耗时/seed 耗时取自实际报告 JSON。

| 阶段 | 完成时间 (UTC) | 距上一阶段 (s) | 说明 | 产出 |
|---|---|---:|---|---|
| M1_initial | 2027-01-01T14:35:05Z | 0.0 | initial 基线工作区（models/views/migrations/scripts/legacy tests） | `task/initial/records/views.py` |
| M1_legacy_tests | 2027-01-01T14:35:57Z | 51.8 | 20 条 legacy 契约测试冻结脚本 | `task/initial/tests/legacy/test_contracts.py` |
| M2_reference_r1 | 2027-01-01T14:38:34Z | 157.9 | 参考解 R1 处方安全视图（reference） | `solution/reference/records/views.py` |
| M3_reference_r2 | 2027-01-01T14:38:48Z | 13.0 | 参考解 R2（FHIR + abnormal）路由 | `solution/reference/emr_site/urls.py` |
| M4_migration_indexes | 2027-01-01T14:38:48Z | 0.0 | 参考解 R3 索引迁移 0002_perf_indexes.py | `solution/reference/records/migrations/0002_perf_indexes.py` |
| M2_golden_gen | 2027-01-01T15:57:50Z | 4742.1 | golden：gen_data.py 副本 | `verifier/goldens/gen_data.py` |
| M1_seed_data | 2027-01-01T16:10:39Z | 769.3 | 确定性数据生成器 + 全量 seed 脚本 | `task/initial/scripts/seed.py` |
| V_verifier_code | 2027-01-01T16:37:05Z | 1586.3 | 独立 verifier（run_verifier.py + oracle.py + goldens） | `verifier/run_verifier.py` |
| V_reference_report | 2027-01-01T16:49:28Z | 742.5 | verifier 参考解 62/62 PASS | `verifier/report.json` |
| V_starter_report | 2027-01-01T16:50:03Z | 35.7 | verifier 初始态 21/62 FAIL | `verifier/starter-report.json` |
| V_trial | 2027-01-01T17:05:46Z | 942.1 | 三档脚本化试做 + 真实模型试做记录 | `trial/trial.json` |
| V_discrimination | 2027-01-01T17:06:50Z | 65.0 | 9 变体判别报告（ALT PASS，S1–S8 FAIL） | `verifier/discrimination-report.json` |
| V_mutation | 2027-01-01T17:06:50Z | 0.0 | 12 逻辑变异体报告 | `verifier/mutation-report.json` |
| V_milestones | 2027-01-01T17:07:58Z | 67.2 | 5 个里程碑检查点记录 | `logs/milestones.log` |
| V_manifest | 2027-01-01T17:16:06Z | 488.0 | MANIFEST.sha256 | `MANIFEST.sha256` |
| V_package_report | 2027-01-01T17:16:06Z | 0.2 | 打包自检 package-report.json | `package-report.json` |
| V_check_package_log | 2027-01-01T17:16:06Z | 0.0 | logs/check_package.log | `logs/check_package.log` |

## 实测等待/耗时（秒）

- verifier 参考解整轮：**47.1 s**（其中全量 seed **10.0 s**）
- verifier 初始态整轮：**35.5 s**（其中全量 seed **8.9 s**）
- runserver 冷启动轮询等待：约 0.3–2 s（verifier setup 内 HTTP 轮询直至 /api/healthz 200）
- 真实模型试做（若已完成）耗时与消息数见 `trial/model-trial/session-meta.json` 与 `trial/TRIAL.md`。
