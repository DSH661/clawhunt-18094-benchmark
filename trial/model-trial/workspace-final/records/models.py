"""ClinicEMR 核心模型（initial 基线：wave R0 已上线一年的生产结构）。

- 外键一律 `db_index=False`（基线未建索引，是 R3 性能改造项之一）
- `encounter.status` 只有 'open' 被使用；'finalized' 语义留待 R3 启用
- `audit_entries` 表已存在但业务代码从不写入（R3 启用）
- `drug_allergy_map` / `drug_interactions` / `drug_dose_limits` 是已在库的参考数据，
  但处方安全规则（R1）尚未在业务代码中执行。
"""
from django.db import models


class Patient(models.Model):
    mrn = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=80)
    gender = models.CharField(max_length=8, default="U")   # M | F
    birth_date = models.DateField()
    id_number = models.CharField(max_length=18)
    phone = models.CharField(max_length=11)
    address = models.CharField(max_length=120, default="")
    blood_type = models.CharField(max_length=4, default="?")
    status = models.CharField(max_length=16, default="active")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patients"
        indexes = [
            models.Index(fields=["name"], name="idx_patients_name_po", opclasses=["varchar_pattern_ops"]),
        ]


class Encounter(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, db_column="patient_id", db_index=False, related_name="encounters")
    encounter_no = models.CharField(max_length=20, unique=True)
    encounter_type = models.CharField(max_length=16, default="outpatient")
    department = models.CharField(max_length=32)
    provider = models.CharField(max_length=64)
    chief_complaint = models.CharField(max_length=200, default="")
    occurred_at = models.DateField()
    status = models.CharField(max_length=16, default="open")   # open | finalized
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "encounters"
        indexes = [
            models.Index(fields=["patient"], name="idx_encounters_patient"),
        ]


class Diagnosis(models.Model):
    encounter = models.ForeignKey(Encounter, on_delete=models.CASCADE, db_column="encounter_id", db_index=False, related_name="diagnoses")
    icd_code = models.CharField(max_length=12)
    dx_name = models.CharField(max_length=80)
    dx_type = models.CharField(max_length=16, default="primary")   # primary | secondary
    note = models.CharField(max_length=200, default="")

    class Meta:
        db_table = "diagnoses"
        indexes = [
            models.Index(fields=["encounter"], name="idx_diagnoses_encounter"),
        ]


class MedicationOrder(models.Model):
    encounter = models.ForeignKey(Encounter, on_delete=models.CASCADE, db_column="encounter_id", db_index=False, related_name="medications")
    drug_code = models.CharField(max_length=24)
    drug_name = models.CharField(max_length=80)
    dosage_mg = models.DecimalField(max_digits=10, decimal_places=2)
    frequency = models.CharField(max_length=24, default="qd")
    route = models.CharField(max_length=24, default="po")
    days = models.IntegerField(default=1)
    status = models.CharField(max_length=16, default="active")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "medication_orders"
        indexes = [
            models.Index(fields=["encounter"], name="idx_medorders_encounter"),
        ]


class LabOrder(models.Model):
    encounter = models.ForeignKey(Encounter, on_delete=models.CASCADE, db_column="encounter_id", db_index=False, related_name="lab_orders")
    test_code = models.CharField(max_length=24)
    test_name = models.CharField(max_length=80)
    status = models.CharField(max_length=16, default="ordered")   # ordered | resulted
    ordered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "lab_orders"
        indexes = [
            models.Index(fields=["encounter"], name="idx_laborders_encounter"),
        ]


class LabResult(models.Model):
    lab_order = models.OneToOneField(LabOrder, on_delete=models.CASCADE, db_column="lab_order_id", related_name="result")
    encounter = models.ForeignKey(Encounter, on_delete=models.CASCADE, db_column="encounter_id", db_index=False, related_name="lab_results")
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, db_column="patient_id", db_index=False, related_name="lab_results")
    value_num = models.DecimalField(max_digits=10, decimal_places=2)
    unit = models.CharField(max_length=16, default="")
    ref_low = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    ref_high = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    stored_flag = models.CharField(max_length=2, default="N")   # 遗留存储字段：可能过期（R2 要求读取时按参考区间重算 abnormal）
    result_at = models.DateTimeField()

    class Meta:
        db_table = "lab_results"
        indexes = [
            models.Index(fields=["encounter"], name="idx_labresults_encounter"),
        ]


class Allergy(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, db_column="patient_id", db_index=False, related_name="allergies")
    allergen_code = models.CharField(max_length=24)
    allergen = models.CharField(max_length=80)
    reaction = models.CharField(max_length=120, default="")
    severity = models.CharField(max_length=16, default="moderate")
    status = models.CharField(max_length=16, default="active")

    class Meta:
        db_table = "allergies"


class DrugAllergyMap(models.Model):
    """参考数据：某过敏原类别覆盖哪些药物（drug_code）。"""
    allergen_code = models.CharField(max_length=24)
    drug_code = models.CharField(max_length=24)

    class Meta:
        db_table = "drug_allergy_map"


class DrugInteraction(models.Model):
    """参考数据：药物-药物相互作用。"""
    drug_a = models.CharField(max_length=24)
    drug_b = models.CharField(max_length=24)
    severity = models.CharField(max_length=16)   # severe | moderate
    description = models.CharField(max_length=200, default="")

    class Meta:
        db_table = "drug_interactions"


class DrugDoseLimit(models.Model):
    """参考数据：单日最大剂量（mg）。"""
    drug_code = models.CharField(max_length=24)
    max_daily_mg = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        db_table = "drug_dose_limits"


class AuditEntry(models.Model):
    actor = models.CharField(max_length=64, default="system")
    action = models.CharField(max_length=64)
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, db_column="patient_id", null=True, blank=True, db_index=False, related_name="audit_entries")
    detail = models.CharField(max_length=500, default="")
    prev_hash = models.CharField(max_length=64, default="")
    entry_hash = models.CharField(max_length=64, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "audit_entries"
        indexes = [
            models.Index(fields=["patient"], name="idx_audit_patient"),
        ]
