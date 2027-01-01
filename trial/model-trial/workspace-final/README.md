# ClinicEMR initial workspace（#18094 / 来源单号 #09081）

基层诊所 EMR 系统的 **initial 基线**（Django 5.2 + psycopg 3 + PostgreSQL 16）：
已上线一年（wave R0），带 20 条既有业务契约测试（`tests/legacy/test_contracts.py`），
并预置了处方安全（过敏映射/药物相互作用/剂量上限）、FHIR 互通、合规审计所需的基础数据表与种子参考数据，
但这些能力**尚未在业务代码中启用**——你的任务是在三轮需求演进（R1 处方安全 → R2 数据互通 → R3 合规与审计）
中逐步实现它们，同时保持既有行为与数据完全兼容。

任务契约见 `../TASK.md`（Harbor 判分以 `verifier/run_verifier.py` 为准）。

## 快速开始（原生 PostgreSQL 16.10）

```powershell
$env:EMR_DB_NAME="emr_18094_dev"; $env:EMR_DB_HOST="127.0.0.1"; $env:EMR_DB_PORT="54330"; $env:EMR_DB_USER="postgres"
python manage.py migrate --noinput
python scripts/seed.py            # 全量固定种子（20,000 患者 / 30,000 就诊 / ...）
python manage.py test tests.legacy -v 1     # 20 条契约测试
python manage.py runserver 127.0.0.1:8000
```

## 目录

- `emr_site/`：settings / urls / wsgi（配置全部来自环境变量 `EMR_*`）
- `records/`：模型（patients / encounters / diagnoses / medication_orders / lab_orders / lab_results / allergies /
  drug_allergy_map / drug_interactions / drug_dose_limits / audit_entries）与 API 视图
- `scripts/seed.py` + `scripts/gen_data.py`：确定性合成数据生成与 COPY 导入
- `tests/legacy/test_contracts.py`：20 条既有契约测试（L01–L20，逐字节冻结，不得修改）
