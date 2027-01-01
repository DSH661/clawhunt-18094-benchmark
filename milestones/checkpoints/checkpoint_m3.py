# -*- coding: utf-8 -*-
"""M3 checkpoint: round 2 R2 interoperability (FHIR Patient + read-time abnormal) implemented and discriminated."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def main():
    v = _lib.read("solution/reference/records/views.py")
    u = _lib.read("solution/reference/emr_site/urls.py")
    kw = ("def fhir_patient", '"resourceType": "Patient"', "http://hl7.org/fhir/StructureDefinition/Patient", "def _abnormal",
          '"abnormal": _abnormal(lr)')
    ref_ok = all(k in v for k in kw) and "api/fhir/Patient/<str:mrn>" in u
    rep = _lib.load_json("verifier/report.json")
    st = _lib.load_json("verifier/starter-report.json")
    disc = _lib.load_json("verifier/discrimination-report.json")
    g_rep = _lib.groups_of(rep).get("I", {})
    i_ok = g_rep.get("passed") == 12 and g_rep.get("total") == 12
    g_st = _lib.groups_of(st).get("I", {})
    starter_ok = g_st.get("passed") == 0 and g_st.get("total") == 12
    s2 = _lib.variant(disc, "S2")
    s2_ok = bool(s2) and s2.get("ok") is True and not ({"I01", "I06", "I08", "I11"} & set(s2.get("failed_ids") or []))
    sb = _lib.load_json("verifier/goldens/schema_baseline.json") or {}
    schema_ok = len(sb.get("columns") or []) == 80
    ok = ref_ok and i_ok and starter_ok and s2_ok and schema_ok
    _lib.finish("M3", "R2 interoperability", ok,
                {"ref_R2_markers": ref_ok, "report_I_group": g_rep, "starter_I_group": g_st, "S2_only_r2_ok": s2_ok, "schema_cols": len(sb.get("columns") or [])})


if __name__ == "__main__":
    main()
