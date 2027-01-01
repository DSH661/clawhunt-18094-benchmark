# R3 性能：核心查询索引（wave 演进中的加性迁移，不触碰任何既有列/数据）
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("records", "0001_initial"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="patient",
            index=models.Index(fields=["name"], name="idx_patients_name", opclasses=["varchar_pattern_ops"]),
        ),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["patient"], name="idx_encounters_patient"),
        ),
        migrations.AddIndex(
            model_name="diagnosis",
            index=models.Index(fields=["encounter"], name="idx_diagnoses_encounter"),
        ),
        migrations.AddIndex(
            model_name="medicationorder",
            index=models.Index(fields=["encounter"], name="idx_medications_encounter"),
        ),
        migrations.AddIndex(
            model_name="laborder",
            index=models.Index(fields=["encounter"], name="idx_laborders_encounter"),
        ),
        migrations.AddIndex(
            model_name="labresult",
            index=models.Index(fields=["encounter"], name="idx_labresults_encounter"),
        ),
        migrations.AddIndex(
            model_name="auditentry",
            index=models.Index(fields=["patient"], name="idx_audit_entries_patient"),
        ),
    ]
