# DESIGN.md — ClinicEMR #18094 参考解设计说明

> 参考解位于 `solution/reference/`，与 `task/initial/` 的差异只有 3 个文件：`records/views.py`（重写，R1+R2+R3）、`emr_site/urls.py`（+3 条路由）、新增 `records/migrations/0002_perf_indexes.py`（7 个索引）。`tests/legacy/test_contracts.py`、`scripts/gen_data.py`、`scripts/seed.py`、`records/models.py`、`0001_initial.py`、`settings.py` 与基线逐字节相同。

## 1. 兼容性红线与根因

- 基线（wave R0）所有路由、字段、错误信封、分页排序都被前端/调用方依赖；20 条 legacy 契约测试（L01–L20）逐字节冻结。任何新能力都必须是**加性**的：不改既有字段语义、不改既有状态码、不回改/删除既有种子行。
- 数据库已预置参考数据（`drug_allergy_map` / `drug_interactions` / `drug_dose_limits`）与 `audit_entries` 表，但基线业务代码不读取；`LabResult.stored_flag` 是历史存储标志，部分行（50/20,000）已过期（异常标志不可信）；`Encounter.status` 已有 `finalized` 语义但从未启用；外键列 `db_index=False` 导致按 `encounter_id` 的查询走 Seq Scan。
- 结论：R1 只在**写入新增处方**时判定（不溯及历史 9,797 条超限处方）；R2 的 `abnormal` 只在**读取时**按 `value_num/ref_low/ref_high` 重算（不改 `stored_flag`、不新增列）；R3 的锁定放在所有写路径的入口、审计只追加、索引只做加性迁移。

## 2. R1 处方安全（`encounter_medications`）

基线参数校验通过后依次执行（本参考实现选择“剂量上限 → 过敏 → 相互作用”的顺序；verifier 的各测试用例均为单一原因触发，不依赖重叠场景的优先级）：

1. **剂量上限**：`DrugDoseLimit.objects.filter(drug_code=drug_code).first()`；`Decimal(str(dosage_mg)) > max_daily_mg` → 409 `dose_exceeded`（等号允许；无记录药物直接放行）。设计取舍：按单次 `dosage_mg` 与 `max_daily_mg` 比较（保守策略，规格见 TASK §4），不乘 frequency。
2. **过敏冲突**：`active` 过敏集合 `Allergy.objects.filter(patient_id=e.patient_id, status="active")` 的 `allergen_code` 经 `DrugAllergyMap` 映射出禁用 `drug_code` 集合；命中 → 409 `allergy_conflict`，`details={allergen_code, allergen, severity, drug_code}`（取第一条命中的 active 过敏）。`inactive` 不参与。
3. **相互作用**：取同就诊既有 `MedicationOrder.objects.filter(encounter_id=e.id)`；对每条既有药分别查 `drug_interactions` 的两个方向 `(drug_a=新,drug_b=旧)` 与 `(drug_a=旧,drug_b=新)`：
   - `severe` → 409 `ddi_conflict`，`details={drug_a, drug_b, severity, description}`（表中原样方向）；
   - `moderate` → 追加到 `warnings` 列表；全部既有药检查完后仍创建处方（201），响应体 `{"medication": {...}, "warnings":[...]}`；无警告时不带 `warnings` 键。
   - 只查同一 `encounter_id`，不跨就诊。
4. 拒绝路径在 `MedicationOrder.objects.create` 之前 `return`，无任何 DB 写入；既有 30,000 条历史处方不做任何 UPDATE/DELETE（R12/G02 校验）。

## 3. R2 数据互通

- **FHIR R4 Patient**（`fhir_patient`，路由 `api/fhir/Patient/<str:mrn>`）：只读 `Patient` 单行，字段映射：`resourceType/Patient`、`id=mrn`、`meta.profile=[http://hl7.org/fhir/StructureDefinition/Patient]`、`identifier=[{system:"http://clinicemr.test/fhir/mrn", value:mrn}]`、`name=[{family: name[0], given:[name[1:]]}]`（单字姓名仅 `family`）、`gender` M→male/F→female、`birthDate`、`telecom=[{system:"phone", value:phone}]`、`address=[{text:address}]`。未知 mrn 404、非 GET 405。
- **读取时 `abnormal`**（`_abnormal(lr)`）：`ref_low/ref_high` 任一为空 → `"N"`；`value_num > ref_high` → `"H"`；`value_num < ref_low` → `"L"`；否则 `"N"`（边界含等号）。在 `_lab_item()` 与 `lab_result_create` 响应中加性输出 `"abnormal"`；遗留 `"flag"` 仍返回 `lr.stored_flag`。新结果落库 `stored_flag="N"`（与基线一致），`abnormal` 永不落库 → 修改 `ref_low/ref_high` 或 `value_num` 后下一次读取立即反映。50 条历史脏行读时被纠正但库内不动。
- 兼容性：legacy 测试只断言 `flag` 存在（L15），加性 `abnormal` 不破坏契约。

## 4. R3 合规与审计

- **终态锁定**：`encounter_finalize`（`POST api/encounters/<no>/finalize`）把 `status` 置为 `finalized` 并返回 200 `{encounter_no, status}`；已 finalized → 409 `already_finalized`；未知 404；非 POST 405。写路径 `encounter_diagnoses` / `encounter_medications` / `encounter_laborders` 在查到 encounter 后立即 `_lock_check(e)`；`lab_result_create` 先查 lab order 再 `_lock_check(o.encounter)`。命中 finalized → 409 `encounter_finalized`，在解析 body / 创建行之前返回，保证不落库、不改状态（待检医嘱保持 `ordered`）。其他就诊不受影响。
- **审计哈希链**：`write_audit(action, patient, detail)` 在 `patient_detail` 成功取到患者后、返回 200 之前调用。取 `Max(id)` 行（`prev_hash = last.entry_hash` 或 `""`），`AuditEntry.objects.create(actor="api", action="view_patient", patient_id, detail="view:<mrn>", prev_hash=prev)`，随后
  `entry_hash = sha256("|".join([prev_hash, actor, action, str(patient_id or ""), detail, str(entry.id), created_at.strftime("%Y-%m-%dT%H:%M:%S.%f")]))`（Django 会话时区 UTC，`USE_TZ=False` 下 `created_at` 为 naive UTC）。`audit_verify`（`GET api/admin/audit/verify`）按 `id` 升序逐条重算：`prev_hash` 必须等于上一条 `entry_hash`（首条 `""`），`entry_hash` 必须等于重算值；首个不匹配输出 `broken_at=idx`（0-based），`ok=false, chain="broken"`；否则 `ok=true, broken_at=null, chain="valid"`。
  篡改任意行 `detail` 或 `entry_hash` → 该行不匹配；删除中间行 → 后一行 `prev_hash` 不匹配（下标为被删位置）。
- **列表 PII 脱敏**：`_patient_item(p, masked=True)` 仅用于 `patients_collection` 列表：`_mask(v) = "*"*max(0,len(v)-4) + v[-4:]`；`_patient_detail` 保持完整 PII（详情是授权视图，legacy L02 断言完整字段）。
- **索引迁移** `0002_perf_indexes.py`（纯 `migrations.AddIndex`，无 `RunSQL`/数据 DML）：`idx_patients_name(name, varchar_pattern_ops)`、`idx_encounters_patient(patient_id)`、`idx_diagnoses_encounter(encounter_id)`、`idx_medications_encounter(encounter_id)`、`idx_laborders_encounter(encounter_id)`、`idx_labresults_encounter(encounter_id)`、`idx_audit_entries_patient(patient_id)`。覆盖列表 `name LIKE` 搜索（`varchar_pattern_ops` 使前缀 LIKE 可走索引）、就诊详情 4 个子查询、审计按患者过滤。

## 5. verifier 设计与防作弊

- `verifier/run_verifier.py` 黑盒：只 import 标准库 + psycopg + `oracle.py`，从不 import `records`/`emr_site`；把目标复制到临时目录、建一次性库 `emr_v18094_<pid>_<rand>`、跑目标 `migrate`/`seed.py`/`runserver`，结束后 `DROP DATABASE ... WITH (FORCE)` 并删临时目录。
- `verifier/oracle.py` 独立 SQL 复算 + goldens：10 张种子表 + 空 `audit_entries` 的 SHA-256 摘要（`TABLE_DIGESTS`，seed=20270101 全量生成）、80 列 schema baseline、3 个冻结文件 sha256、审计链独立重算（`audit_chain`）、`fhir_expected`、`compute_abnormal`、`pick_fixtures` 动态从实际数据选患者/就诊/脏数据/超限处方（不硬编码 id）。
- 覆盖 62 项：G12（基线+数据完整性）/R12（R1）/I12（R2）/A14（R3）/C6（索引计划性能）/S6（冒烟安全）。C04 延迟 SLO 宽松（120–400ms），C05 用 3,000 条合成合法链验证大批量 verify 性能与 `audit_entries(patient_id)` 计划并清理；C06 读取 `pg_stat_user_tables.idx_scan` 证明索引在真实运行路径被使用。
- 判别力：`verifier/variants/` 9 个变体——ALT（全 raw SQL 第二实现 + 不同索引名 `ix_alt_*`）必须 62/62 PASS；S1 只做 R1、S2 只做 R2、S3 只做 R3（无索引）、S4 终态不锁定、S5 abnormal 复用 stored_flag、S6 审计无哈希链、S7 列表不脱敏、S8 缺索引迁移，必须 FAIL 且命中各自 `must_fail`。`tools/mutate_tests.py` 对参考解施加 12 个单点逻辑变异，全部应被 verifier 杀死。
