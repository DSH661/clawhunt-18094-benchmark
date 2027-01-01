# -*- coding: utf-8 -*-
"""Independent oracle + goldens for the ClinicEMR #18094 verifier.

Uses only plain SQL (psycopg) and the documented HTTP contract.  It never imports
target code (`records` / `emr_site`).  Goldens were captured from a real full-scale
seed (seed=20270101: 20,000 patients / 30,000 encounters / ...).
"""
from __future__ import annotations

import datetime
import hashlib
import json
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOLDENS = HERE / "goldens"

POLICY = "clinicemr-evolution-18094-v1"

TABLE_COLS = {
    "patients": ["id", "mrn", "name", "gender", "birth_date", "id_number", "phone", "address",
                 "blood_type", "status", "created_at", "updated_at"],
    "encounters": ["id", "patient_id", "encounter_no", "encounter_type", "department", "provider",
                   "chief_complaint", "occurred_at", "status", "created_at"],
    "diagnoses": ["id", "encounter_id", "icd_code", "dx_name", "dx_type", "note"],
    "medication_orders": ["id", "encounter_id", "drug_code", "drug_name", "dosage_mg", "frequency",
                          "route", "days", "status", "created_at"],
    "lab_orders": ["id", "encounter_id", "test_code", "test_name", "status", "ordered_at"],
    "lab_results": ["id", "lab_order_id", "encounter_id", "patient_id", "value_num", "unit",
                    "ref_low", "ref_high", "stored_flag", "result_at"],
    "allergies": ["id", "patient_id", "allergen_code", "allergen", "reaction", "severity", "status"],
    "drug_allergy_map": ["id", "allergen_code", "drug_code"],
    "drug_interactions": ["id", "drug_a", "drug_b", "severity", "description"],
    "drug_dose_limits": ["id", "drug_code", "max_daily_mg"],
    "audit_entries": ["id", "actor", "action", "patient_id", "detail", "prev_hash", "entry_hash", "created_at"],
}

# Expected row counts right after a clean full seed.
BASELINE_COUNTS = {
    "patients": 20000, "encounters": 30000, "diagnoses": 36000, "medication_orders": 30000,
    "lab_orders": 24000, "lab_results": 20000, "allergies": 7000,
    "drug_allergy_map": 5, "drug_interactions": 6, "drug_dose_limits": 10, "audit_entries": 0,
}

# Golden sha256 digests of the full seeded tables (ordered by id, "|"-joined, str(), "\n" per row).
TABLE_DIGESTS = {
    "patients": "6d15c4d2aba8c30b228cccf4cb75386ebee9a8c29ff961f7294c54dd3b36e67b",
    "encounters": "a1221b776c57135a9d4d791778c7cb598906f036aafda665bf1393a5784a3d56",
    "diagnoses": "7c19d434377739bc1b9539f7b37b2bd4cbbe23e79e7d3ce62a7389877ebc3825",
    "medication_orders": "f922d9a3c3c0ae020ee16b9faff129547c9f0e9015a7b7dd1faa99d6514091c6",
    "lab_orders": "bd984c2ed2c2e3354d9865bc49290d7359492c2685f0eafe37a8e655f3d53ab6",
    "lab_results": "ece2ec78019a2b47699317d77d43f3ab91882f16e190ae938e5675f9784f5850",
    "allergies": "2d3e2f931cfec08c19080883a84e7d3ad5086bf75f4293fc0850af9202068640",
    "drug_allergy_map": "3d329b773a501a7f238b29f266257e9dac03d07dfcc8b87bd17440e3dda3e06d",
    "drug_interactions": "b8f6872e1fcd7c179631ded87e1579589973b2f122fa6b75164a7f1b4ed208e5",
    "drug_dose_limits": "c87cca55ac073395350ac12e99fe52cf5b1a196f0a6948f28745369193f02476",
    "audit_entries": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
}

GOLDEN_SHA256 = {
    "legacy_test_contracts.py": "52ea67d924cb7296c7c5e00fa1bdd90168460ec1251039456c8bb942df192df0",
    "gen_data.py": "b4b4d4a3b48716e42337f8e1006ff7c93b21ce28310f9c1e70d4e1cd5524d49b",
    "seed.py": "74325fc1ffbe239d87fd95d28271c326844ce248c4757601dd7631b58c7a8d94",
}

# Reference data (must stay exactly as seeded; a solution must not edit it).
DRUG_ALLERGY_MAP = {
    "PENICILLIN": {"AMOX-500", "AMP-250"},
    "SULFA": {"SULF-TMP"},
    "ASPIRIN": {"ASA-100"},
    "CEPHALOSPORIN": {"CEF-250"},
}
DRUG_DOSE_LIMITS = {
    "AMOX-500": Decimal("3000.00"), "AMP-250": Decimal("2000.00"), "SULF-TMP": Decimal("1600.00"),
    "ASA-100": Decimal("300.00"), "WARF-2.5": Decimal("10.00"), "MET-500": Decimal("2000.00"),
    "LIS-10": Decimal("40.00"), "CEF-250": Decimal("1000.00"), "IBU-400": Decimal("1200.00"),
    "SIM-20": Decimal("80.00"),
}
DRUG_INTERACTIONS = [
    ("WARF-2.5", "ASA-100", "severe"),
    ("WARF-2.5", "IBU-400", "severe"),
    ("LIS-10", "IBU-400", "moderate"),
    ("LIS-10", "SULF-TMP", "moderate"),
    ("SIM-20", "CEF-250", "moderate"),
    ("MET-500", "CEF-250", "moderate"),
]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_cell(v):
    if v is None:
        return ""
    if isinstance(v, datetime.datetime):
        if v.tzinfo is not None:
            v = v.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return v.isoformat(sep=" ")
    return str(v)


def table_digest(cur, table, where="", params=None):
    cols = TABLE_COLS[table]
    sql = "SELECT %s FROM %s %s ORDER BY id" % (", ".join(cols), table, where)
    cur.execute(sql, params or [])
    h = hashlib.sha256()
    n = 0
    for row in cur.fetchall():
        h.update(("|".join(_norm_cell(v) for v in row) + "\n").encode("utf-8"))
        n += 1
    return h.hexdigest(), n


def mask(v):
    v = v or ""
    if not v:
        return v
    return ("*" * max(0, len(v) - 4)) + v[-4:]


def compute_abnormal(value, lo, hi):
    if lo is None or hi is None:
        return "N"
    value = Decimal(str(value))
    lo = Decimal(str(lo))
    hi = Decimal(str(hi))
    if value > hi:
        return "H"
    if value < lo:
        return "L"
    return "N"


def audit_hash(prev_hash, actor, action, patient_id, detail, entry_id, created_at):
    if getattr(created_at, "tzinfo", None) is not None:
        created_at = created_at.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    raw = "|".join([prev_hash or "", actor or "", action or "", str(patient_id or ""), detail or "",
                    str(entry_id), created_at.strftime("%Y-%m-%dT%H:%M:%S.%f")])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def audit_chain(rows):
    """rows: ordered by id, tuples (id, actor, action, patient_id, detail, prev_hash, entry_hash, created_at).
    Returns (broken_at, recomputed_hashes)."""
    prev = ""
    computed = []
    broken_at = None
    for idx, r in enumerate(rows):
        _id, actor, action, patient_id, detail, prev_hash, entry_hash, created_at = r
        expect = audit_hash(prev, actor, action, patient_id, detail, _id, created_at)
        computed.append(expect)
        if broken_at is None and (prev_hash != prev or entry_hash != expect):
            broken_at = idx
        prev = entry_hash
    return broken_at, computed


def fhir_expected(p):
    """p: mapping with mrn,name,gender,birth_date,phone,address."""
    name = p["name"] or ""
    family = name[0] if name else ""
    given = name[1:] if len(name) > 1 else ""
    name_obj = {"family": family, "given": [given]} if given else {"family": family}
    return {
        "resourceType": "Patient",
        "id": p["mrn"],
        "name": name_obj,
        "gender": "male" if p["gender"] == "M" else "female",
        "birthDate": p["birth_date"].isoformat() if hasattr(p["birth_date"], "isoformat") else str(p["birth_date"]),
        "phone": p["phone"],
        "address": p["address"],
    }


def pick_fixtures(cur):
    fx = {}
    cur.execute("SELECT id, mrn, name, gender, birth_date, phone, address FROM patients ORDER BY id LIMIT 1")
    r = cur.fetchone()
    fx["patient"] = {"id": int(r[0]), "mrn": r[1], "name": r[2], "gender": r[3],
                     "birth_date": r[4], "phone": r[5], "address": r[6]}
    cur.execute("SELECT id, mrn, name, gender, birth_date, phone, address FROM patients WHERE gender = 'F' ORDER BY id LIMIT 1")
    r = cur.fetchone()
    fx["patient_f"] = {"id": int(r[0]), "mrn": r[1], "name": r[2], "gender": r[3],
                       "birth_date": r[4], "phone": r[5], "address": r[6]}
    cur.execute(
        "SELECT e.id, e.encounter_no, e.patient_id FROM encounters e "
        "WHERE EXISTS (SELECT 1 FROM diagnoses d WHERE d.encounter_id = e.id) "
        "AND EXISTS (SELECT 1 FROM medication_orders m WHERE m.encounter_id = e.id) "
        "AND EXISTS (SELECT 1 FROM lab_results l WHERE l.encounter_id = e.id) "
        "ORDER BY e.id LIMIT 1")
    r = cur.fetchone()
    fx["encounter"] = {"id": int(r[0]), "encounter_no": r[1], "patient_id": int(r[2])}
    cur.execute(
        "SELECT l.id, l.encounter_id, l.lab_order_id, l.value_num, l.ref_low, l.ref_high, l.stored_flag "
        "FROM lab_results l WHERE l.ref_low IS NOT NULL AND l.ref_high IS NOT NULL AND l.stored_flag <> "
        "CASE WHEN l.value_num > l.ref_high THEN 'H' WHEN l.value_num < l.ref_low THEN 'L' ELSE 'N' END "
        "ORDER BY l.id LIMIT 8")
    fx["dirty_labs"] = [{"id": int(x[0]), "encounter_id": int(x[1]), "lab_order_id": int(x[2]),
                         "value_num": x[3], "ref_low": x[4], "ref_high": x[5], "stored_flag": x[6]}
                        for x in cur.fetchall()]
    cur.execute(
        "SELECT m.id, m.encounter_id, m.encounter_id, m.drug_code, m.dosage_mg, d.max_daily_mg "
        "FROM medication_orders m JOIN drug_dose_limits d ON d.drug_code = m.drug_code "
        "WHERE m.dosage_mg > d.max_daily_mg ORDER BY m.id LIMIT 1")
    r = cur.fetchone()
    fx["over_limit_med"] = {"id": int(r[0]), "encounter_id": int(r[1]), "drug_code": r[3],
                            "dosage_mg": r[4], "max_daily_mg": r[5]}
    # encounter that has >=2 medications including a moderate-interaction pair candidate
    cur.execute("SELECT encounter_id FROM medication_orders GROUP BY encounter_id ORDER BY count(*) DESC, encounter_id LIMIT 1")
    fx["med_heavy_encounter_id"] = int(cur.fetchone()[0])
    return fx


def load_schema_baseline():
    return json.loads((GOLDENS / "schema_baseline.json").read_text(encoding="utf-8"))


def now_utc():
    return datetime.datetime.utcnow()
