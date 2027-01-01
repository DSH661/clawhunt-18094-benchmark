# -*- coding: utf-8 -*-
"""M2 checkpoint: round 1 R1 prescription safety implemented and discriminated (S1 only-R1 passes R group)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def main():
    v = _lib.read("solution/reference/records/views.py")
    kw = ("allergy_conflict", "dose_exceeded", "ddi_conflict", "warnings", "max_daily_mg", "DrugAllergyMap", 'status="active"')
    ref_ok = all(k in v for k in kw)
    rep = _lib.load_json("verifier/report.json")
    st = _lib.load_json("verifier/starter-report.json")
    disc = _lib.load_json("verifier/discrimination-report.json")
    g_rep = _lib.groups_of(rep).get("R", {})
    r_ok = g_rep.get("passed") == 12 and g_rep.get("total") == 12
    st_failed = set(_lib.failed_of(st))
    starter_ok = {"R01", "R04", "R08"} <= st_failed
    s1 = _lib.variant(disc, "S1")
    s1_ok = bool(s1) and s1.get("ok") is True and not ({"R01", "R04", "R08", "R10"} & set(s1.get("failed_ids") or []))
    ok = ref_ok and r_ok and starter_ok and s1_ok
    _lib.finish("M2", "R1 prescription safety", ok,
                {"ref_R1_markers": ref_ok, "report_R_group": g_rep, "starter_R01_R04_R08_failed": starter_ok, "S1_only_r1_ok": s1_ok})


if __name__ == "__main__":
    main()
