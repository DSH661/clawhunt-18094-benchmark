# rubric.md — #18094 ClinicEMR 多轮需求演进题包验收表

共 **34** 条可判定条目（是/否）：视觉 8 条、功能 14 条、定量 12 条。每条都能用「是/否」判定，机器可读版本见 `rubric.json`（字段 id/category/criterion/method/evidence）。

| ID | 类别 | 判定标准（是/否） | 判定方法 | 证据 | 判定 |
|---|---|---|---|---|---|
| R01 | 视觉 | 题包目录结构清晰，README 一页可读懂四件套（TASK/initial/reference/verifier）与验证命令，无缺失目录 | 目录扫描 + tools/check_package.py | README.md；package-report.json 4/4 | 是 |
| R02 | 视觉 | verifier 报告（reference/starter/discrimination/mutation）均为可读 UTF-8 JSON，含分组通过数与失败 ID 清单 | 读取 verifier/*.json | verifier/report.json summary.groups；starter-report.json failed ids | 是 |
| R03 | 视觉 | verifier 报告逐项包含 id/group/title/ok/evidence，证据可追溯到具体请求或 SQL | json 字段检查 | verifier/report.json checks[].evidence | 是 |
| R04 | 视觉 | task/TASK.md 结构分节：业务背景/既有契约/环境数据/三轮需求/性能 SLO/允许禁止/交付物 | 读取 task/TASK.md | task/TASK.md 第 1–8 节 | 是 |
| R05 | 视觉 | rubric.md 与 rubric.json 条目一一对应，每条含类别/判定（是/否）/方法/证据 | 脚本对比条目数与标题 | rubric.json / rubric.md | 是 |
| R06 | 视觉 | logs/ 原始输出日志命名直观（verifier-reference/starter/discrimination/mutation/trial/milestones/legacy-tests/bench/clean-repro/check_package/anti-cheat） | 目录扫描 | logs/ | 是 |
| R07 | 视觉 | 包内文档不出现绝对 Windows 用户路径，命令均为相对路径可复制 | 文本扫描 | check_package task/docs 检查 | 是 |
| R08 | 视觉 | README/BENCHMARKS/BASELINE/TASK 中的关键数字（62/62、21/62、9,797、50、P95）互相一致 | 交叉比对文本 | README.md；solution/BENCHMARKS.md；task/docs/BASELINE.md；task/TASK.md | 是 |
| F01 | 功能 | 20 条 legacy 契约测试逐字节冻结（initial==reference==golden）且全部通过 | verifier S01/S02 + sha256 | verifier/report.json S01/S02；verifier/goldens/legacy_test_contracts.py | 是 |
| F02 | 功能 | R0 基线 G 组 12 项在 initial 与 reference 均全过（CRUD/分页排序/错误信封/校验/405/500 无堆栈） | verifier G 组 | verifier/report.json G=12/12；starter-report.json G=12/12 | 是 |
| F03 | 功能 | R1 过敏冲突：active 过敏经 drug_allergy_map 拦截（5 药全映射）返回 409 allergy_conflict + details，inactive 忽略 | verifier R01–R03 | verifier/report.json R01,R02,R03 | 是 |
| F04 | 功能 | R1 剂量上限：dosage_mg == max_daily_mg 允许，+0.01 拒绝 409 dose_exceeded，无上限药物放行 | verifier R04–R05 | verifier/report.json R04,R05 | 是 |
| F05 | 功能 | R1 严重相互作用：WARF+ASA 与 WARF+IBU 两个处方顺序均 409 ddi_conflict（details.severity=severe） | verifier R06–R07 | verifier/report.json R06,R07 | 是 |
| F06 | 功能 | R1 moderate 相互作用不拦截且返回 warnings（含 description，可多条，顺序无关） | verifier R08,R10 | verifier/report.json R08,R10 | 是 |
| F07 | 功能 | R1 相互作用仅限同一就诊不跨就诊；被拒绝的处方不落库不改动既有处方 | verifier R09,R11 | verifier/report.json R09,R11 | 是 |
| F08 | 功能 | R1 仅对新增处方生效：30,000 条历史处方逐字节不变，9,797 条超限历史处方仍可读 | verifier R12 + G02 | verifier/report.json R12 evidence；oracle TABLE_DIGESTS | 是 |
| F09 | 功能 | R2 FHIR R4 Patient 端点：resourceType/id/meta.profile/identifier/name(family+given)/gender/birthDate/telecom/address，单字姓名/404/405 | verifier I01–I05 | verifier/report.json I01–I05 | 是 |
| F10 | 功能 | R2 abnormal 读取时按参考区间计算 H/L/N（边界含等号、缺失界限 N），在 POST result、encounter detail、/api/labs 三处返回 | verifier I06–I10 | verifier/report.json I06–I10 | 是 |
| F11 | 功能 | R2 50 条历史脏 stored_flag 行：flag 保留存储值，abnormal 实时计算；改 ref 界限后读取立即翻转且不落库 | verifier I08,I11,I12 | verifier/report.json I08,I11,I12 | 是 |
| F12 | 功能 | R3 finalize 终态锁定：finalize 200、再次 409 already_finalized；finalized 后诊断/处方/检验医嘱/结果写入 409 encounter_finalized 且按就诊隔离 | verifier A01–A05 | verifier/report.json A01–A05 | 是 |
| F13 | 功能 | R3 审计：成功详情访问追加 view_patient；SHA-256 哈希链独立可重算；verify 正确；篡改 detail/entry_hash/删行可定位并可恢复；append-only 且仅详情写审计 | verifier A06–A10,A13,A14 | verifier/report.json A06–A10,A13,A14 | 是 |
| F14 | 功能 | R3 列表 PII 脱敏（id_number/phone 仅末 4 位，长度不变，无明文泄漏），详情仍返回完整 PII | verifier A11–A12 | verifier/report.json A11,A12 | 是 |
| Q01 | 定量 | 种子数据行数精确：20,000/30,000/36,000/30,000/24,000/20,000/7,000 + 参考数据 5/6/10，audit_entries 初始 0 | verifier G01 | verifier/report.json G01 evidence | 是 |
| Q02 | 定量 | 10 张种子表 + 空 audit_entries 的 SHA-256 golden 摘要一致（migrations/解法未改既有数据） | verifier G02 | verifier/report.json G02 evidence；oracle.TABLE_DIGESTS | 是 |
| Q03 | 定量 | 7 个核心索引存在且 valid+ready（patients(name varchar_pattern_ops) + 6 个外键/审计列，索引名自由） | verifier C01 | verifier/report.json C01 evidence | 是 |
| Q04 | 定量 | 6 条核心查询 EXPLAIN (FORMAT JSON) 无 Seq Scan 且使用索引 | verifier C02 | verifier/report.json C02 evidence | 是 |
| Q05 | 定量 | schema 加性保持：80 个基线列的名称/类型/可空/长度/精度完全一致 | verifier C03 | verifier/report.json C03；verifier/goldens/schema_baseline.json | 是 |
| Q06 | 定量 | 延迟 SLO：healthz≤120ms、patients/detail/encounter/labs/fhir≤250ms、audit verify≤400ms（P95，0 错误） | verifier C04 | verifier/report.json C04 evidence（参考解实测 16.03/64.71/70.95/75.13/64.90/69.15/65.47 ms） | 是 |
| Q07 | 定量 | 3,000 条合法批量审计链 verify P95≤800ms 且 audit_entries(patient_id) 查询走索引，清理后链仍有效 | verifier C05 | verifier/report.json C05 evidence（实测 P95 114.91 ms） | 是 |
| Q08 | 定量 | 3 次就诊详情读取使 encounters/diagnoses/medication_orders/lab_orders/lab_results 的 pg_stat idx_scan 均增长≥1 | verifier C06 | verifier/report.json C06 evidence（实测各 +3） | 是 |
| Q09 | 定量 | 参考解 verifier 62/62 PASS；空提交 initial 21/62 FAIL（41 项设计内失败） | verifier report + starter-report | verifier/report.json；verifier/starter-report.json | 是 |
| Q10 | 定量 | 判别力：ALT 62/62 PASS；S1–S8 共 8 个偷懒变体全部 FAIL 且命中 must_fail；12 个逻辑变异体 12/12 killed | verifier/check_discrimination.py + tools/mutate_tests.py | verifier/discrimination-report.json；verifier/mutation-report.json | 是 |
| Q11 | 定量 | 3 个冻结文件 sha256 与 goldens 一致且 initial==reference（legacy 测试/gen_data.py/seed.py） | verifier S02 + check_package | verifier/report.json S02 evidence；verifier/oracle.py GOLDEN_SHA256 | 是 |
| Q12 | 定量 | verifier 全量运行时间 < 1200s（实测约 55s，含全量 seed 9.0s），受 Harbor verifier timeout 约束 | report.json elapsed_seconds/seed_seconds | verifier/report.json elapsed_seconds=39.3/seed_seconds=9.0；task.toml timeout_seconds=1200 | 是 |

## 使用说明

- **视觉**：题包结构、报告/日志可读性、文档一致性与路径规范；全部为/否可由 `tools/check_package.py` 与目录/文本扫描判定。
- **功能**：映射验收标准 1、2、3、5 与三轮需求 R1/R2/R3；全部由 `verifier/run_verifier.py` 的 62 项检查逐项判定（每项 ok 即「是」）。
- **定量**：映射验收标准 1、2、3、4 的可测数字（数据规模、golden 摘要、索引/计划、延迟 SLO、批量审计、判分分数、判别/变异结果、运行时间）。
- 判定规则：条目全部证据成立为「是」，任一证据缺失/数字不符为「否」；交付前全部条目应为「是」（当前实测全部为「是」，见 `verifier/*.json` 与 `logs/`）。

## 验收标准映射

| 订单验收标准 | 对应条目 |
|---|---|
| 1. Harbor 任务环境（说明/环境/参考解/判分测试齐全、可复现） | R01–R08、F01–F02、Q01–Q12、F03–F14 |
| 2. 参考解通过判分、空提交不通过 | F01–F14、Q09 |
| 3. 测试经变异测试验证并附结果 | Q10、F03–F14（mutation-report.json） |
| 4. 里程碑拆解、依赖图、各里程碑检查点 | `milestones/`、Q12、logs/milestones.log |
| 5. 模型试做与反作弊审计记录 | `trial/`、`audit/`、F01、F08、Q11 |
| 6. 来源与授权说明 | R07、`LICENSE`、`SOURCES.md`、`THIRD-PARTY.md`、`UNIQUENESS.md` |
