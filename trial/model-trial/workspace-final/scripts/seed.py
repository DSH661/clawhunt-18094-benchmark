#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ClinicEMR 确定性种子导入（PostgreSQL COPY）。

Usage:
    python scripts/seed.py                 # 全量（20,000 患者 / 30,000 就诊 / 36,000 诊断 / 30,000 处方 /
                                           #       24,000 检验医嘱 / 20,000 检验结果 / 7,272 过敏 / 参考数据）
    python scripts/seed.py --scale small   # 2,000 / 3,000 / 3,600 / 3,000 / 2,400 / 2,000 / ~700（开发用）
    python scripts/seed.py --seed 1        # 换种子（仅供实验；判分固定 20270101）
幂等：重复运行（--truncate）后各表行数与内容一致（固定种子）。
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "emr_site.settings")
import django  # noqa: E402
django.setup()
import psycopg  # noqa: E402
from django.conf import settings  # noqa: E402

from scripts import gen_data  # noqa: E402


def dsn():
    db = settings.DATABASES["default"]
    return "postgresql://%s:%s@%s:%s/%s" % (db["USER"], db["PASSWORD"], db["HOST"], db["PORT"], db["NAME"])


def seed(patients, encounters, diagnoses, medications, lab_orders, lab_results, allergies, seed_value=gen_data.SEED):
    t0 = time.time()
    conn = psycopg.connect(dsn())
    conn.autocommit = False
    with conn.cursor() as c:
        c.execute("SET LOCAL synchronous_commit = off")
    with conn.cursor() as cur:
        cur.execute("SET TIME ZONE 'UTC'")
        cur.execute("TRUNCATE audit_entries, lab_results, lab_orders, medication_orders, diagnoses, "
                    "encounters, allergies, patients, drug_allergy_map, drug_interactions, drug_dose_limits RESTART IDENTITY")
        with cur.copy("COPY patients (id, mrn, name, gender, birth_date, id_number, phone, address, blood_type, status, created_at, updated_at) FROM STDIN") as cp:
            for row in gen_data.gen_patients(patients):
                cp.write_row(row)
        with cur.copy("COPY encounters (id, patient_id, encounter_no, encounter_type, department, provider, chief_complaint, occurred_at, status, created_at) FROM STDIN") as cp:
            for row in gen_data.gen_encounters(encounters, patients):
                cp.write_row(row)
        with cur.copy("COPY diagnoses (id, encounter_id, icd_code, dx_name, dx_type, note) FROM STDIN") as cp:
            for row in gen_data.gen_diagnoses(diagnoses, encounters, patients):
                cp.write_row(row)
        with cur.copy("COPY medication_orders (id, encounter_id, drug_code, drug_name, dosage_mg, frequency, route, days, status, created_at) FROM STDIN") as cp:
            for row in gen_data.gen_medications(medications, encounters, patients):
                cp.write_row(row)
        with cur.copy("COPY lab_orders (id, encounter_id, test_code, test_name, status, ordered_at) FROM STDIN") as cp:
            for row in gen_data.gen_lab_orders(lab_orders, encounters):
                cp.write_row(row)
        with cur.copy("COPY lab_results (id, lab_order_id, encounter_id, patient_id, value_num, unit, ref_low, ref_high, stored_flag, result_at) FROM STDIN") as cp:
            for row in gen_data.gen_lab_results(lab_results, lab_orders, encounters, patients):
                cp.write_row(row)
        with cur.copy("COPY allergies (id, patient_id, allergen_code, allergen, reaction, severity, status) FROM STDIN") as cp:
            for row in gen_data.gen_allergies(allergies, patients):
                cp.write_row(row)
        dam, ddi, ddl = gen_data.gen_reference_data()
        with cur.copy("COPY drug_allergy_map (id, allergen_code, drug_code) FROM STDIN") as cp:
            for row in dam:
                cp.write_row(row)
        with cur.copy("COPY drug_interactions (id, drug_a, drug_b, severity, description) FROM STDIN") as cp:
            for row in ddi:
                cp.write_row(row)
        with cur.copy("COPY drug_dose_limits (id, drug_code, max_daily_mg) FROM STDIN") as cp:
            for row in ddl:
                cp.write_row(row)
        for table, n in (("patients", patients), ("encounters", encounters), ("diagnoses", diagnoses),
                         ("medication_orders", medications), ("lab_orders", lab_orders), ("lab_results", lab_results),
                         ("allergies", allergies)):
            cur.execute("SELECT setval(pg_get_serial_sequence('%s','id'), %s)" % (table, n))
        for table in ("patients", "encounters", "diagnoses", "medication_orders", "lab_orders", "lab_results", "allergies"):
            cur.execute("ANALYZE %s" % table)
    conn.commit()
    conn.close()
    return round(time.time() - t0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", choices=["small", "full"], default="full")
    ap.add_argument("--seed", type=int, default=gen_data.SEED)
    ap.add_argument("--patients", type=int, default=None)
    ap.add_argument("--encounters", type=int, default=None)
    ap.add_argument("--diagnoses", type=int, default=None)
    ap.add_argument("--medications", type=int, default=None)
    ap.add_argument("--lab-orders", type=int, default=None)
    ap.add_argument("--lab-results", type=int, default=None)
    ap.add_argument("--allergies", type=int, default=None)
    args = ap.parse_args()
    if args.scale == "small":
        d = (2000, 3000, 3600, 3000, 2400, 2000, 700)
    else:
        d = (gen_data.PATIENTS, gen_data.ENCOUNTERS, gen_data.DIAGNOSES, gen_data.MEDICATIONS,
             gen_data.LAB_ORDERS, gen_data.LAB_RESULTS, gen_data.ALLERGIES)
    p = args.patients or d[0]
    e = args.encounters or d[1]
    dx = args.diagnoses or d[2]
    m = args.medications or d[3]
    lo = args.lab_orders or d[4]
    lr = args.lab_results or d[5]
    al = args.allergies or d[6]
    secs = seed(p, e, dx, m, lo, lr, al, args.seed)
    print("seed: OK patients=%d encounters=%d diagnoses=%d medications=%d lab_orders=%d lab_results=%d allergies=%d secs=%.1f" % (
        p, e, dx, m, lo, lr, al, secs))


if __name__ == "__main__":
    main()
