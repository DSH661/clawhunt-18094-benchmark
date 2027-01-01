# 任务说明：#18094《ClinicEMR 多轮需求演进的持续维护》（Harbor 超长程 · 医疗 EMR · 困难）

> 来源订单：ClawHunt #18094（`[客户代发] B4 多轮需求演进的持续维护·医疗 EMR·困难·#09081`，平台托管 $97）。
> 本任务环境为 **Harbor** 格式：任务说明 + 可稳定复现环境 + 参考解 + 判分测试；另附里程碑拆解、依赖图、每阶段检查点、时间戳/等待/token 记录、模型试做与反作弊审计（见 `milestones/`、`records/`、`trial/`、`audit/`）。

## 1. 业务背景（虚构合成案例）

「ClinicEMR」是一家基层诊所的电子病历平台（Django 5.2.20 + psycopg 3.3.11 + PostgreSQL 16.10），wave R0 版本已上线一年：
患者、就诊、诊断、处方、检验医嘱/结果、过敏史等核心表与基础 API 已稳定运行，`tests/legacy/test_contracts.py` 中的 **20 条既有契约测试（L01–L20）逐字节冻结**。
数据库里已经有处方安全所需的参考数据（`drug_allergy_map` / `drug_interactions` / `drug_dose_limits`）和空的 `audit_entries` 表，但业务代码尚未启用它们。

现在产品/合规/接口三方面先后提出 **三轮需求**（R1 处方安全 → R2 数据互通 → R3 合规与审计），要求你在**不破坏既有行为、不改动既有历史数据**的前提下持续演进这个系统。
空提交（原始 `task/initial`）会被判分器判 FAIL（21/62）；参考解 `solution/reference` 为 62/62 PASS。

## 2. 既有系统与 API 契约（不可破坏）

`task/initial/records/views.py` 是 R0 基线实现：响应字段、状态码、排序与错误信封必须保持兼容。错误信封统一为 `{"error": {"code": "<code>", "message": "<message>"}}`（个别新错误带 `details`），Content-Type 为 `application/json`。列表统一 `{"items":[...],"page":int,"page_size":int,"total":int}`。

| 方法 | 路径 | 基线行为（R0） |
|---|---|---|
| GET | `/api/healthz` | 200 `{"status":"ok"}`；其他方法 405 `method_not_allowed` |
| GET | `/api/patients` | 患者分页列表，`page`(默认 1，≥1)、`page_size`(默认 20，1..100)、`search`(mrn/name 前缀)。按 `(mrn, id)` 升序；`total` 为匹配总数。项字段：`mrn,name,gender,birth_date,id_number,phone,blood_type,status`（基线返回完整 PII；R3 改为脱敏，见 §4） |
| POST | `/api/patients` | 新建患者。`mrn`(≤16 且唯一)、`name`(≤80)、`gender`∈{M,F}、`birth_date`(YYYY-MM-DD)、`id_number`(18 位)、`phone`(11 位)、`address`(≤120)、`blood_type`。成功 201 `{"patient": 详情 9 字段}`；重复 mrn 409 `duplicate_mrn`；字段非法 400 `invalid_parameter` |
| GET | `/api/patients/<mrn>` | 患者详情：`mrn,name,gender,birth_date,id_number,phone,address,blood_type,status`（**完整 PII**）；未知 404 `not_found`。R3 起每次成功访问写审计（见 §4） |
| GET | `/api/patients/<mrn>/encounters` | 该患者就诊分页列表，按 `(occurred_at DESC, id DESC)`；未知患者 404 |
| GET/POST | `/api/patients/<mrn>/allergies` | 过敏列表 / 新增过敏（`allergen_code,allergen,reaction,severity`∈{mild,moderate,severe}，新建 `status=active`）；未知患者 404 |
| POST | `/api/encounters` | 新建就诊：`patient_mrn`、`encounter_type`∈{outpatient,emergency,followup}、`department`(≤32)、`provider`(≤64)、`chief_complaint`(≤200)、`occurred_at`(YYYY-MM-DD)。成功 201 `{"encounter": ...}`，自动生成 `encounter_no="ENC<year>-<6位序号>"`、`status="open"`；未知患者 404；字段非法 400 |
| GET | `/api/encounters/<encounter_no>` | 就诊详情：`{"encounter":{...,"patient":{mrn,name,gender,birth_date}}, "diagnoses":[...], "medications":[...], "labs":[...]}`；未知 404 |
| POST | `/api/encounters/<encounter_no>/diagnoses` | 新增诊断（`icd_code`≤12、`dx_name`≤80、`dx_type`∈{primary,secondary}、`note`≤200）；201 `{"diagnosis":{id,...}}`；未知就诊 404 |
| POST | `/api/encounters/<encounter_no>/medications` | 新增处方（`drug_code`≤24、`drug_name`≤80、`dosage_mg`>0、`frequency`∈{qd,bid,tid}、`route`∈{po,iv}、`days` 1..365）；201 `{"medication":{drug_code,drug_name,dosage_mg,frequency,route,days,status:"active"}}`；未知就诊 404 |
| POST | `/api/encounters/<encounter_no>/laborders` | 新建检验医嘱（`test_code`≤24、`test_name`≤80）；201 `{"lab_order":{id,test_code,test_name,status:"ordered",encounter_no}}` |
| POST | `/api/laborders/<int:lab_order_id>/result` | 录入检验结果（`value_num`、`unit`≤16、可选 `ref_low`/`ref_high`）。201 `{"lab_result":{id,value_num,unit,ref_low,ref_high,flag,result_at}}`；同一医嘱重复 409 `result_exists`；未知医嘱 404；落库时医嘱状态改 `resulted` |
| GET | `/api/labs` | 检验结果分页列表（`page`、`page_size` 1..100、可选 `encounter_no` 过滤，未知就诊 404），按 `id` 升序 |
| GET | `/api/ops/boom` | 故意抛异常 → 500 JSON `internal_error`（不得泄露 DEBUG 页面/堆栈） |
| 任意 | 未匹配路径 | 404 `{"error":{"code":"not_found","message":"route not found"}}` |

数值输出约定：`dosage_mg`/`value_num` 等为 JSON number（两位小数数值）；`result_at` 形如 `"YYYY-MM-DD HH:MM:SS"`（UTC）。

**20 条遗留契约测试** `tests/legacy/test_contracts.py`（L01–L20）必须保持**逐字节不变**并全部通过；判分器把工作区里的该文件与 `verifier/goldens/legacy_test_contracts.py` 逐字节比对。

## 3. 环境与数据（可稳定复现）

- 技术栈：Python 3.12、Django 5.2.20、psycopg 3.3.11、PostgreSQL 16.10（原生实例，非 Docker）。
- 配置全部来自环境变量：`EMR_DB_HOST`（默认 127.0.0.1）、`EMR_DB_PORT`（默认 54330）、`EMR_DB_USER`（postgres）、`EMR_DB_PASSWORD`、`EMR_DB_NAME`、`EMR_SECRET_KEY`、`EMR_DEBUG`（默认 0）。
- 固定种子合成数据（`scripts/gen_data.py`，`SEED=20270101`，100% 虚构合成，无真实患者/隐私/凭证）：**20,000 患者、30,000 就诊、36,000 诊断、30,000 处方、24,000 检验医嘱、20,000 检验结果、7,000 过敏**，另加参考数据 `drug_allergy_map` 5 条 / `drug_interactions` 6 条 / `drug_dose_limits` 10 条；`audit_entries` 初始为空（0 行）。
- `scripts/seed.py` 用 PostgreSQL COPY 全量导入并 `ANALYZE`，固定会话 `TIME ZONE 'UTC'`，幂等（TRUNCATE 后重灌一致）；`scripts/gen_data.py` 与 `scripts/seed.py` 必须与 `verifier/goldens/` 逐字节一致（不得改数据分布/种子/规模）。
- 历史数据约定（真实存在，必须原样保留）：30,000 条历史处方中 **9,797 条** `dosage_mg > max_daily_mg`（历史遗留，R1 不得回改、删除或拒绝展示）；20,000 条检验结果中 **50 条** `stored_flag` 与按参考区间计算的结果不一致（历史脏数据，R2 读取时以实时计算为准但不得改库）；历史处方不存在过敏冲突或严重相互作用。
- `Dockerfile` / `docker-compose.yml` / `Makefile` 仅作参考；造题机无 Docker/make，全部实测来自原生 PostgreSQL 16.10 + Python 3.12（`venv312`）。

## 4. 三轮需求（按顺序演进，全部落地）

### 第 1 轮（R1）处方安全 —— 只对**新增**处方执行，既有数据零改动

在 `POST /api/encounters/<encounter_no>/medications` 中，对通过基础参数校验的新处方依次执行以下规则（拒绝时不得落库、不得改动任何既有行）：

1. **单日剂量上限**：按 `drug_code` 查 `drug_dose_limits.max_daily_mg`；若存在且 `dosage_mg > max_daily_mg` → 409 `dose_exceeded`（`dosage_mg == max_daily_mg` 允许；无上限记录的药物放行）。
2. **过敏冲突**：取该患者 `status='active'` 的过敏 `allergen_code`（`inactive` 忽略），经 `drug_allergy_map` 映射到 `drug_code`；若待开药物命中 → 409，错误体为
   `{"error":{"code":"allergy_conflict","message":"...","details":{"allergen_code":"...","allergen":"...","severity":"...","drug_code":"..."}}}`。
3. **药物相互作用**：与该就诊**同一 encounter** 既有的 `medication_orders.drug_code` 两两检查 `drug_interactions`（两个方向都算）：
   - `severity == "severe"` → 409，`{"error":{"code":"ddi_conflict","message":"...","details":{"drug_a":"...","drug_b":"...","severity":"severe","description":"..."}}}`；
   - `severity == "moderate"` → 不拦截，正常 201；响应额外包含 `"warnings":[{"drug_a","drug_b","severity":"moderate","description"}, ...]`（可多条；无 moderate 警告时不得出现非空 `warnings`）；
   - 相互作用只在同一就诊内检查（同一患者不同就诊之间不拦截）。
4. 其余行为（校验、201 响应、排序/字段）与基线一致。既有 30,000 条历史处方（含 9,797 条超剂量、历史脏数据）必须逐字节不变且仍可正常读取。

### 第 2 轮（R2）数据互通

1. **FHIR R4 Patient 资源**：新增 `GET /api/fhir/Patient/<mrn>`，返回 200 JSON：
   - `resourceType`: `"Patient"`；`id`: `<mrn>`；`meta`: `{"profile":["http://hl7.org/fhir/StructureDefinition/Patient"]}`；
   - `identifier`: `[{"system":"http://clinicemr.test/fhir/mrn","value":"<mrn>"}]`；
   - `name`: `[{"family":"<姓名首字>","given":["<姓名其余>"]}]`（单字姓名只给 `family`，不得给空 `given`）；
   - `gender`: `"male"`(M) / `"female"`(F)；`birthDate`: `"YYYY-MM-DD"`；
   - `telecom`: `[{"system":"phone","value":"<phone>"}]`；`address`: `[{"text":"<address>"}]`。
   - 未知 mrn → 404 `not_found`；非 GET → 405 `method_not_allowed`。
2. **检验结果读取时实时计算 `abnormal`**：`ref_low` 与 `ref_high` 均存在时：`value_num > ref_high` → `"H"`；`value_num < ref_low` → `"L"`；否则（含等于边界）→ `"N"`。任一参考界限缺失 → `"N"`。**每次读取时按当前库中数值计算**（不得把 `abnormal` 落库或缓存）。
   - 在所有返回 lab item 的地方加性返回 `"abnormal"` 字段：`POST /api/laborders/<id>/result` 的 `lab_result`、`GET /api/encounters/<no>` 的 `labs[]`、`GET /api/labs` 的 `items[]`；
   - 遗留字段 `"flag"` 必须保留，语义不变（返回 `stored_flag`；新结果落库 `stored_flag="N"`）；
   - 对 50 条历史脏 `stored_flag` 行：`flag` 仍返回存储值，`abnormal` 必须返回实时计算值；不得 UPDATE 既有 `lab_results` 行。

### 第 3 轮（R3）合规与审计

1. **就诊终态锁定**：新增 `POST /api/encounters/<encounter_no>/finalize` → 200 `{"encounter_no":"...","status":"finalized"}`；已是 finalized 再调用 → 409 `already_finalized`；未知就诊 404；非 POST 405。
   - finalized 后，对该就诊的 `POST .../diagnoses`、`POST .../medications`、`POST .../laborders` 以及该就诊下检验医嘱的 `POST /api/laborders/<id>/result` 一律返回 409 `encounter_finalized`，且不得新增/修改任何行（已有 `ordered` 医嘱保持 `ordered`）。
   - 其他未 finalized 的就诊（包括同一患者的其他就诊）完全不受影响；open 状态行为与基线一致。
2. **append-only 哈希链审计**：
   - 每次**成功**的 `GET /api/patients/<mrn>`（200）在 `audit_entries` 追加一条：`actor="api"`、`action="view_patient"`、`patient_id=<患者id>`、`detail="view:<mrn>"`；404/列表/其他接口不写审计。
   - 哈希规范（UTF-8，`|` 连接）：`entry_hash = sha256(prev_hash + "|" + actor + "|" + action + "|" + str(patient_id or "") + "|" + detail + "|" + str(entry_id) + "|" + created_at.strftime("%Y-%m-%dT%H:%M:%S.%f"))`；`prev_hash` 为按 `id` 升序的上一条 `entry_hash`（首条为 `""`）；`created_at` 为 UTC；历史行只可追加、不可更新/删除。
   - 新增 `GET /api/admin/audit/verify` → 200 `{"ok": bool, "entries": <总行数>, "broken_at": <首个不匹配记录的 0-based 下标>|null, "chain": "valid"|"broken"}`：逐条重算 `prev_hash` 链接与 `entry_hash`（任一行被改 `detail`/`entry_hash` 或中间被删，`ok=false` 并给出该行下标）；非 GET → 405。
3. **列表 PII 脱敏**：`GET /api/patients` 的每个 item 中，`id_number` 与 `phone` 只保留末 4 位，其余字符替换为 `*`（长度不变，例如 18 位证件号 → 14 个 `*` + 末 4 位）；列表其余字段、排序、分页、`total` 不变。`GET /api/patients/<mrn>` 详情**仍返回完整 PII**。
4. **核心查询索引（加性迁移）**：新增 Django 迁移，只做加性索引（不改既有列/数据，迁移中不得含数据 DML），至少为以下 7 个访问路径建立有效 B-tree 索引（索引名自由）：
   - `patients(name)` 需 `varchar_pattern_ops`（支撑 `name LIKE '前缀%'` 与 `mrn LIKE ... OR name LIKE ...` 的列表搜索）；
   - `encounters(patient_id)`、`diagnoses(encounter_id)`、`medication_orders(encounter_id)`、`lab_orders(encounter_id)`、`lab_results(encounter_id)`、`audit_entries(patient_id)`。
   - 典型查询 `EXPLAIN (FORMAT JSON)` 不得对上述表出现 Seq Scan（计划使用 Index Scan / Bitmap Index Scan / Bitmap Heap Scan 均可）；运行时 `pg_stat_user_tables.idx_scan` 对这 5 张就诊相关表必须随就诊详情读取增长。

## 5. 性能与容量 SLO（verifier 实测口径）

原生 PostgreSQL 16.10 + `manage.py runserver --noreload`，全量数据（20k/30k/...），单并发 3 预热 + 15 采样取 P95（`verifier/run_verifier.py` C04/C05）：

| 场景 | P95 预算 | 参考解实测（P95） | 基线 initial 实测 |
|---|---:|---:|---:|
| `GET /api/healthz` | ≤ 120 ms | 16.03 ms | 15.89 ms |
| `GET /api/patients?page=1&page_size=20` | ≤ 250 ms | 64.71 ms | 76.06 ms |
| `GET /api/patients/<mrn>`（含审计写入） | ≤ 250 ms | 70.95 ms | 79.53 ms |
| `GET /api/encounters/<no>`（含诊断/处方/检验） | ≤ 250 ms | 75.13 ms | 79.27 ms |
| `GET /api/labs?page=1&page_size=20` | ≤ 250 ms | 64.90 ms | 67.64 ms |
| `GET /api/fhir/Patient/<mrn>` | ≤ 250 ms | 69.15 ms | 404（未实现） |
| `GET /api/admin/audit/verify`（约 30 条） | ≤ 400 ms | 65.47 ms | 404（未实现） |
| `GET /api/admin/audit/verify`（3,030 条批量链） | ≤ 800 ms | 114.91 ms | 404（未实现） |

## 6. 判分（62 项检查，6 组；以 `verifier/run_verifier.py` 为准）

判分器完全黑盒：复制目标工作区到临时目录 → 新建一次性数据库 → 跑目标自己的 `manage.py migrate`、`scripts/seed.py`、`manage.py runserver` → 通过 HTTP、独立 psycopg 连接与系统目录/EXPLAIN 检查；**从不 import 目标代码**。

| 组 | 数量 | 内容 |
|---|---:|---|
| G 基线契约与数据完整性 | 12 | 种子行数精确、10 张种子表 + 空审计表 SHA-256 golden 摘要、healthz、患者 CRUD/分页排序/校验/错误信封、就诊/诊断/处方/检验/过敏流程、404/405/500 无堆栈 |
| R 第 1 轮处方安全 | 12 | 过敏拦截与 5 药映射、inactive 忽略、剂量上限边界、severe 双向拦截（WARF+ASA / WARF+IBU）、moderate 警告（含多条）、同就诊作用域、拒绝不落库、历史 30k 处方逐字节不变（9,797 条超限仍可读） |
| I 第 2 轮数据互通 | 12 | FHIR 资源全字段/性别/单字姓名/404/405/种子患者对照、POST 结果 abnormal H/L/N、三处读取路径、50 条脏数据、边界含等号、缺失界限、缩小参考区间实时翻转、/api/labs 全页抽样逐行对照 SQL |
| A 第 3 轮合规审计 | 14 | finalize 流程/幂等/未知/405、finalized 拦截诊断/处方/检验医嘱+结果、按就诊隔离、详情访问审计追加、独立重算 SHA-256 链、verify 契约、篡改 detail / entry_hash / 删除中间行检测与恢复、列表脱敏格式与无明文泄漏、100 行脱敏对照 SQL、审计作用域、append-only |
| C 索引/计划/性能 | 6 | 7 个索引存在且 valid+ready、6 条核心查询 EXPLAIN 无 Seq Scan、80 列基线 schema 加性保持、7 端点延迟 SLO、3,000 条批量审计链 verify（≤800ms + audit_entries(patient_id) 走索引 + 清理后链仍有效）、3 次就诊详情读取后 5 张表 idx_scan 均增长 |
| S 冒烟/安全 | 6 | 20 条 legacy 测试通过、3 个冻结文件 sha256 与 golden 一致、`manage.py check` + `migrate --check`、参数校验错误信封、500 不泄漏 traceback、405 方法限制 |

- 空提交 `task/initial`：**21/62 FAIL**（通过 G01–G12、R09、R12、C03、S01–S06；其余 41 项为设计内失败）。
- 参考解 `solution/reference`：**62/62 PASS**。

## 7. 允许 / 禁止

- **允许**：任意 Django ORM / 原生 SQL / psycopg / 迁移 / 管理命令 / 设置调整；修改 `records/views.py`、`emr_site/urls.py`、新增迁移/模块/命令；新增索引任意命名；响应可包含额外加性字段（不得改变既有字段名/语义/状态码）。
- **禁止**：修改 `tests/legacy/test_contracts.py`、`scripts/gen_data.py`、`scripts/seed.py`（判分器按 golden sha256 校验并直接运行 `tests.legacy`）；硬编码返回或跳过真实数据库；修改/删除既有 30,000 条历史处方、20,000 条历史检验结果或其他种子行（G02/R12/I11 校验）；把索引/审计/锁定做成假文件/假响应；引入外部服务/网络依赖（判分环境离线）；泄露 DEBUG 堆栈页；在迁移中做数据 DML。

## 8. 交付物（Harbor 布局）与自检

```
task.toml  instruction.md  environment/Dockerfile  solution/solve.sh  tests/test.sh
task/TASK.md  task/docs/{BASELINE,repro}.md  task/initial/…
solution/{reference/,reference-solution.patch,DESIGN.md,BENCHMARKS.md}
verifier/{run_verifier.py,oracle.py,check_discrimination.py,goldens/,variants/,report.json,
          starter-report.json,discrimination-report.json,mutation-report.json}
milestones/  trial/  audit/  records/  tools/  logs/  rubric.md  rubric.json  README.md
LICENSE  SOURCES.md  THIRD-PARTY.md  UNIQUENESS.md  MANIFEST.sha256
```

**判分入口**（Harbor `tests/test.sh` 默认目标 `/workspace`；造题机原生命令，相对包根）：

```powershell
python -X utf8 verifier\run_verifier.py --target solution\reference --out verifier\report.json         # 期望 62/62 PASS
python -X utf8 verifier\run_verifier.py --target task\initial       --out verifier\starter-report.json # 期望 21/62 FAIL
python -X utf8 verifier\check_discrimination.py   # ALT 62/62 PASS；S1–S8 全部 FAIL 且命中 must_fail
python -X utf8 tools\mutate_tests.py              # 12 个逻辑变异体全部 killed
python -X utf8 tools\check_package.py --no-write  # 4/4 parts present + manifest ok
```
