# ClawHunt #18094 — ClinicEMR 多轮需求演进的持续维护（Harbor 超长程 · 医疗 EMR · 困难）

来源订单：ClawHunt **#18094**（`[客户代发] B4 多轮需求演进的持续维护·医疗 EMR·困难·#09081`，平台托管 $97）。
本仓库是该订单的完整 Harbor 题包：任务说明 + 可稳定复现环境 + 参考解 + 独立判分测试；另附里程碑拆解与依赖图、每阶段检查点、时间戳/等待/token 记录、模型试做与反作弊审计、来源与授权说明。

## 一页速览

| 项 | 内容 |
|---|---|
| 业务域 | ClinicEMR 基层诊所 EMR（Django 5.2.20 + psycopg 3.3.11 + PostgreSQL 16.10） |
| 任务形态 | 已上线一年的 wave R0 基线（20 条冻结 legacy 测试全绿）上做 **三轮需求演进**，既有行为零回归、既有数据零改动 |
| 第 1 轮 R1 | 处方安全：过敏映射拦截 `allergy_conflict`、严重相互作用拦截 `ddi_conflict`、moderate 警告 `warnings`、单日剂量上限 `dose_exceeded`；仅对新增处方生效 |
| 第 2 轮 R2 | 数据互通：`GET /api/fhir/Patient/<mrn>`（FHIR R4 Patient）；检验结果读取时按参考区间实时计算加性字段 `abnormal`（保留遗留 `flag`） |
| 第 3 轮 R3 | 合规与审计：就诊终态锁定（`finalize` → 写入 409 `encounter_finalized`）、患者详情访问 append-only SHA-256 哈希链审计（`/api/admin/audit/verify`）、患者列表 PII 脱敏、7 个核心查询索引的加性迁移 |
| 数据规模（固定种子 20270101） | 20,000 患者 / 30,000 就诊 / 36,000 诊断 / 30,000 处方 / 24,000 检验医嘱 / 20,000 检验结果 / 7,000 过敏（+ 5/6/10 条参考数据）；历史处方 9,797 条超剂量上限；检验结果 50 条 stored_flag 为脏数据 |
| 判分 | `verifier/run_verifier.py` 黑盒判分 **62 项检查**（G 基线 12 / R R1 12 / I R2 12 / A R3 14 / C 索引性能 6 / S 冒烟安全 6），独立 SQL oracle + golden 摘要，不 import 目标代码 |
| 实测 | 参考解 **62/62 PASS**（约 55 s，含全量 seed 9.0 s）；initial 空提交 **21/62 FAIL**（41 项设计内失败）；ALT（全 raw SQL 第二实现 + 不同索引名）**62/62 PASS**；S1–S8 全部 FAIL 且命中 must_fail；12 个逻辑变异体 **12/12 killed** |

## 目录

```
task.toml  instruction.md  environment/Dockerfile  solution/solve.sh  tests/test.sh
task/TASK.md  task/docs/{BASELINE,repro}.md  task/initial/…（初始工作区，可直接运行）
solution/reference/…（参考解）  solution/reference-solution.patch  solution/DESIGN.md  solution/BENCHMARKS.md
verifier/{run_verifier.py, oracle.py, check_discrimination.py, goldens/, variants/, report.json,
          starter-report.json, discrimination-report.json, mutation-report.json}
milestones/{milestones.md, milestones.json, run_all.py, checkpoints/checkpoint_m1..m5.py}
trial/（TRIAL.md、trial.json、model-trial/）  audit/（ANTI_CHEAT.md、anti_cheat_checks.json）
records/（timeline.json、tokens.json、timestamps.md、tokens.md、trajectory_template.json）
tools/{check_package.py, make_manifest.py, mutate_tests.py, run_trial.py, run_anti_cheat.py, gen_records.py}
logs/  rubric.md  rubric.json  README.md  LICENSE  SOURCES.md  THIRD-PARTY.md  UNIQUENESS.md  MANIFEST.sha256
```

## 复现（原生 PostgreSQL 16.10 + Python 3.12；造题机无 Docker/make，相关脚本仅作参考交付）

```powershell
$env:EMR_DB_HOST="127.0.0.1"; $env:EMR_DB_PORT="54330"; $env:EMR_DB_USER="postgres"; $env:EMR_DB_PASSWORD=""
$env:EMR_DB_NAME="emr_18094_demo"; $env:EMR_SECRET_KEY="local-dev-secret"; $env:EMR_DEBUG="0"
cd task\initial
python -X utf8 manage.py migrate --noinput
python -X utf8 scripts\seed.py                 # seed: OK ... secs≈9
python -X utf8 manage.py test tests.legacy -v 1  # Ran 20 tests ... OK

cd ..\..
python -X utf8 verifier\run_verifier.py --target solution\reference --out verifier\report.json         # 62/62 PASS
python -X utf8 verifier\run_verifier.py --target task\initial       --out verifier\starter-report.json # 21/62 FAIL
python -X utf8 verifier\check_discrimination.py   # 9 variants: ALT 62/62 PASS, S1–S8 FAIL -> ALL OK
python -X utf8 tools\mutate_tests.py              # 12 mutants, 12 killed, alive=0
python -X utf8 tools\run_trial.py                 # 三档试做记录（empty/partial/full）
python -X utf8 milestones\run_all.py              # MILESTONES 5/5 OK
python -X utf8 tools\run_anti_cheat.py            # ANTI_CHEAT 16/16 OK
python -X utf8 tools\check_package.py --no-write  # 4/4 parts present + manifest ok
```

判分入口（Harbor）：`tests/test.sh` 调用 `verifier/run_verifier.py --target ${TARGET:-/workspace}`，退出码 0 iff 62/62。
也可用 `task/initial/docker-compose.yml`（PostgreSQL 16 + 应用容器）形式理解环境，但造题机未执行 Docker。

## 关键实测数字

- 参考解 verifier：**62/62 PASS**，verifier 内部耗时 39.3 s（全量 seed 9.0 s）。
- initial（空提交）：**21/62 FAIL**，41 项设计内失败：R01–R08、R10–R11、I01–I12、A01–A14、C01、C02、C04–C06（R09/R12/C03 在基线也成立，属正常）。
- C04 参考解 P95（ms）：healthz 16.03 / patients 列表 64.71 / 患者详情含审计写 70.95 / 就诊详情 75.13 / labs 列表 64.90 / FHIR 69.15 / audit verify 65.47；C05 3,000 条批量审计链 verify P95 114.91 ms。
- 详见 `solution/BENCHMARKS.md`、`logs/`、`verifier/*.json`。
