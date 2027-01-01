# ALT 变体：与参考解等价但索引命名完全不同的加性迁移（验证 verifier 不绑定索引名）
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("records", "0001_initial"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="patient",
            index=models.Index(fields=["name"], name="ix_alt_pat_name", opclasses=["varchar_pattern_ops"]),
        ),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["patient"], name="ix_alt_enc_pat"),
        ),
        migrations.AddIndex(
            model_name="diagnosis",
            index=models.Index(fields=["encounter"], name="ix_alt_dx_enc"),
        ),
        migrations.AddIndex(
            model_name="medicationorder",
            index=models.Index(fields=["encounter"], name="ix_alt_med_enc"),
        ),
        migrations.AddIndex(
            model_name="laborder",
            index=models.Index(fields=["encounter"], name="ix_alt_labord_enc"),
        ),
        migrations.AddIndex(
            model_name="labresult",
            index=models.Index(fields=["encounter"], name="ix_alt_labres_enc"),
        ),
        migrations.AddIndex(
            model_name="auditentry",
            index=models.Index(fields=["patient"], name="ix_alt_audit_pat"),
        ),
    ]
