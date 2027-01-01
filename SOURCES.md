# 来源与授权（SOURCES）

本 #18094 题包（ClinicEMR 多轮需求演进的持续维护 · 医疗 EMR · 困难）为 **100% 原创 + 固定种子合成** 作品，无真实医疗数据、无真实患者/个人隐私、无有效凭证、无第三方受版权限制内容：

| 组成部分 | 来源 | 授权 |
|---|---|---|
| `task/TASK.md`、`task/docs/*`、`solution/DESIGN.md`、`solution/BENCHMARKS.md`、`README.md`、`rubric.*`、`milestones/`、`trial/`、`audit/`、`records/` | 本任务（W4）原创撰写 | MIT + 中英双语 AI 训练/评测/改写授权（见 `LICENSE`） |
| `task/initial/`（Django 5.2 工程、11 张表的 models、`records/views.py` R0 基线实现、`emr_site/urls.py`、`tests/legacy/test_contracts.py` 20 条冻结契约测试、`scripts/gen_data.py` + `scripts/seed.py`） | 原创代码 | 同上 |
| `solution/reference/`（R1/R2/R3 全部能力：`records/views.py`、`emr_site/urls.py`、`records/migrations/0002_perf_indexes.py`） | 原创代码 | 同上 |
| `verifier/`（`run_verifier.py` 62 项检查、`oracle.py` 独立 SQL oracle + goldens、`check_discrimination.py`、9 个变体：ALT raw-SQL 第二实现 + S1–S8 偷懒变体） | 原创代码 | 同上 |
| `tools/`（`check_package.py`、`make_manifest.py`、`mutate_tests.py`、`run_trial.py`、`run_anti_cheat.py`、`gen_records.py`） | 原创代码 | 同上 |
| 种子数据（20,000 患者、30,000 就诊、36,000 诊断、30,000 处方、24,000 检验医嘱、20,000 检验结果、7,000 过敏、5 条过敏映射 / 6 条相互作用 / 10 条剂量上限） | `scripts/gen_data.py` 以固定种子 `20270101` 确定性生成；姓名由固定字表组合、证件号/手机号按合成规则生成、地址为虚构街道与号码，检验值为合成数值 | 同上（纯合成，可自由用于训练与评测） |
| 文档中的耗时/延迟/通过数等数字 | 本机原生 PostgreSQL 16.10 + Python 3.12 真实运行日志（`logs/`、`verifier/*.json`） | 同上 |

- 无真实生产数据、无真实 PII（患者姓名/证件号/手机号/地址/检验值全部虚构合成）、无 API key / 密码 / token / 私钥。
- 第三方依赖（不随包分发源码）：Django 5.2.20（BSD-3-Clause）、psycopg 3.3.11（LGPL-3.0，仅作为未修改的库链接使用）、PostgreSQL 16.10（PostgreSQL License）；详见 `THIRD-PARTY.md`。
- 匿名取回后即可离线复现；不需要任何外部账号、服务或商业素材。
