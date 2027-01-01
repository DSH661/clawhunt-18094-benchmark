# -*- coding: utf-8 -*-
"""M4 checkpoint: round 3 R3 compliance/audit + additive index migration implemented and discriminated."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def main():
    v = _lib.read("solution/reference/records/views.py")
    u = _lib.read("solution/reference/emr_site/urls.py")
    m2 = _lib.read("solution/reference/records/migrations/0002_perf_indexes.py")
    kw = ("def encounter_finalize", "already_finalized", "encounter_finalized", "def write_audit", "_audit_chain_hash",
          "def audit_verify", "def _mask", "masked=True", '"chain": "valid" if ok else "broken"')
    ref_ok = all(k in v for k in kw) and "finalize" in u and "api/admin/audit/verify" in u
    mig_ok = m2.count("migrations.AddIndex(") == 7 and "varchar_pattern_ops" in m2 and "RunSQL" not in m2
    rep = _lib.load_json("verifier/report.json")
    st = _lib.load_json("verifier/starter-report.json")
    disc = _lib.load_json("verifier/discrimination-report.json")
    g = _lib.groups_of(rep)
    ac_ok = g.get("A", {}).get("passed") == 14 and g.get("C", {}).get("passed") == 6
    gs = _lib.groups_of(st)
    starter_ok = gs.get("A", {}).get("passed") == 0 and gs.get("C", {}).get("passed") == 1
    s3 = _lib.variant(disc, "S3")
    s8 = _lib.variant(disc, "S8")
    s3_ok = bool(s3) and s3.get("ok") is True and not ({"A01", "A07", "A11", "A13"} & set(s3.get("failed_ids") or []))
    s8_ok = bool(s8) and s8.get("ok") is True and {"C01", "C02"} <= set(s8.get("failed_ids") or [])
    ok = ref_ok and mig_ok and ac_ok and starter_ok and s3_ok and s8_ok
    _lib.finish("M4", "R3 compliance/audit + indexes", ok,
                {"ref_R3_markers": ref_ok, "migration_7_addindex": mig_ok, "report_A_C": {"A": g.get("A"), "C": g.get("C")},
                 "starter_A_C": {"A": gs.get("A"), "C": gs.get("C")}, "S3_only_r3_ok": s3_ok, "S8_no_indexes_ok": s8_ok})


if __name__ == "__main__":
    main()
